"""Google Gemini REST API client helpers for model discovery, text generation, batch embeddings, and tool calling."""

import asyncio
from datetime import datetime, timezone
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from typing import Optional

log = logging.getLogger("creatoriq.llm")

_DEFAULT_PRIMARY_MODEL = "gemini-2.5-flash"
_DEFAULT_FALLBACK_MODELS = ("gemini-2.5-flash-lite", "gemini-2.0-flash")
_DEFAULT_EMBED_MODEL = "gemini-embedding-001"
_DISCOVERY_TTL_SECONDS = 3600

_state_lock = threading.Lock()
_discovery_cache: dict = {
    "fetched_at": 0.0,
    "chat_models": [],
    "embed_models": [],
}
_health_state: dict = {
    "model_resolved": None,
    "embedding_model_resolved": None,
    "last_error": None,
    "last_error_at": None,
}


class EmbeddingProviderError(RuntimeError):
    """Raised when the configured embedding provider fails during indexing or retrieval."""


def _record_error(message: str) -> None:
    """Record the latest LLM/embedding error for /ai/health diagnostics."""
    with _state_lock:
        _health_state["last_error"] = message
        _health_state["last_error_at"] = datetime.now(timezone.utc).isoformat()


def _clear_error() -> None:
    """Clear last_error after a successful Gemini call."""
    with _state_lock:
        _health_state["last_error"] = None
        _health_state["last_error_at"] = None


def reset_llm_state_for_tests() -> None:
    """Reset cached discovery and health state (for unit tests)."""
    with _state_lock:
        _discovery_cache["fetched_at"] = 0.0
        _discovery_cache["chat_models"] = []
        _discovery_cache["embed_models"] = []
        _health_state["model_resolved"] = None
        _health_state["embedding_model_resolved"] = None
        _health_state["last_error"] = None
        _health_state["last_error_at"] = None


def _api_key() -> str:
    """Read the configured Gemini/LLM API key from environment variables."""
    return (os.getenv("LLM_API_KEY") or os.getenv("GEMINI_API_KEY") or "").strip()


def llm_is_configured() -> bool:
    """Return True if an LLM API key is available."""
    return bool(_api_key())


def _max_output_tokens() -> int:
    """Return safe output token limit (high enough for thinking models)."""
    try:
        return max(1024, int(os.getenv("LLM_MAX_OUTPUT_TOKENS", "2048")))
    except ValueError:
        return 2048


def _configured_chat_models() -> list[str]:
    """Return ordered, deduplicated chat models from env configuration."""
    primary = (os.getenv("LLM_MODEL") or _DEFAULT_PRIMARY_MODEL).strip()
    raw_fallbacks = os.getenv("LLM_FALLBACK_MODELS", "")
    fallbacks = [m.strip() for m in raw_fallbacks.split(",") if m.strip()] if raw_fallbacks else list(_DEFAULT_FALLBACK_MODELS)
    seen: list[str] = []
    for m in [primary, *fallbacks]:
        if m and m not in seen:
            seen.append(m)
    return seen


def _configured_embed_model() -> str:
    """Return the configured embedding model name."""
    return (os.getenv("LLM_EMBED_MODEL") or _DEFAULT_EMBED_MODEL).strip()


def discover_gemini_models(force_refresh: bool = False) -> dict:
    """Query Gemini v1beta models.list and cache supported chat and embedding models."""
    key = _api_key()
    if not key:
        return {"chat_models": [], "embed_models": []}

    now = time.monotonic()
    with _state_lock:
        if not force_refresh and _discovery_cache["fetched_at"] > 0 and (now - _discovery_cache["fetched_at"]) < _DISCOVERY_TTL_SECONDS:
            return {
                "chat_models": list(_discovery_cache["chat_models"]),
                "embed_models": list(_discovery_cache["embed_models"]),
            }

    url = "https://generativelanguage.googleapis.com/v1beta/models"
    req = urllib.request.Request(
        url,
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        msg = f"models.list failed: {exc}"
        log.warning(msg)
        _record_error(msg)
        return {"chat_models": [], "embed_models": []}

    chat_models: list[str] = []
    embed_models: list[str] = []
    for entry in data.get("models") or []:
        name = str(entry.get("name") or "")
        short_name = name.removeprefix("models/")
        methods = entry.get("supportedGenerationMethods") or []
        if "generateContent" in methods:
            chat_models.append(short_name)
        if "embedContent" in methods:
            embed_models.append(short_name)

    with _state_lock:
        _discovery_cache["fetched_at"] = now
        _discovery_cache["chat_models"] = chat_models
        _discovery_cache["embed_models"] = embed_models
    return {"chat_models": chat_models, "embed_models": embed_models}


def _chat_models() -> list[str]:
    """Return ordered chat models filtered by models.list when discovery succeeded."""
    configured = _configured_chat_models()
    discovered = discover_gemini_models().get("chat_models") or []
    if not discovered:
        return configured
    available_set = set(discovered)
    filtered = [m for m in configured if m in available_set]
    if filtered:
        return filtered
    # If none of the configured names exist in models.list, prefer any discovered flash model
    flash_discovered = [m for m in discovered if "flash" in m]
    return flash_discovered[:3] or discovered[:3] or configured


def _extract_text_from_response(data: dict, model: str) -> Optional[str]:
    """Extract non-thinking text from generateContent response, logging blocked/empty/truncated outputs."""
    prompt_feedback = data.get("promptFeedback") or {}
    block_reason = prompt_feedback.get("blockReason")
    if block_reason:
        msg = f"Gemini model {model} blocked prompt: {block_reason}"
        log.warning(msg)
        _record_error(msg)
        return None

    candidates = data.get("candidates") or []
    if not candidates:
        msg = f"Gemini model {model} returned no candidates"
        log.warning(msg)
        _record_error(msg)
        return None

    cand = candidates[0]
    finish_reason = cand.get("finishReason")
    parts = cand.get("content", {}).get("parts") or []
    # Filter out internal reasoning parts (`thought: true`) so only user-facing text is returned
    visible_parts = [p for p in parts if not p.get("thought")]
    text = "".join(p.get("text", "") for p in visible_parts).strip()

    if not text:
        has_thoughts = any(p.get("thought") for p in parts)
        if has_thoughts:
            msg = f"Gemini model {model} returned thinking-only output (finishReason={finish_reason})"
        else:
            msg = f"Gemini model {model} returned empty output (finishReason={finish_reason})"
        log.warning(msg)
        _record_error(msg)
        return None

    if finish_reason == "MAX_TOKENS":
        log.warning("Gemini model %s output truncated at MAX_TOKENS (%s)", model, _max_output_tokens())
    _clear_error()
    return text


def _post_generate_content(payload: dict, key: str, timeout: int) -> tuple[Optional[dict], Optional[str]]:
    """Send generateContent across candidate models, returning (response_dict, resolved_model)."""
    last_err = None
    for model in _chat_models():
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            with _state_lock:
                _health_state["model_resolved"] = model
            return data, model
        except urllib.error.HTTPError as exc:
            body_preview = ""
            try:
                body_preview = exc.read().decode("utf-8", errors="ignore")[:200]
            except Exception:
                pass
            last_err = f"Gemini model {model} HTTP {exc.code}: {body_preview or exc.reason}"
            if exc.code in (404, 429, 500, 502, 503, 504):
                log.warning("%s; trying fallback model", last_err)
                continue
            _record_error(last_err)
            raise
        except Exception as exc:
            last_err = f"Gemini model {model} error: {exc}"
            log.warning(last_err)
            continue

    if last_err:
        _record_error(last_err)
    return None, None


def generate_ai_text(prompt: str, system_prompt: str = "", response_mime_type: Optional[str] = None) -> Optional[str]:
    """Call Google Gemini generateContent REST API when LLM_API_KEY is configured."""
    key = _api_key()
    if not key:
        return None

    gen_cfg: dict = {"temperature": 0.4, "maxOutputTokens": _max_output_tokens()}
    if response_mime_type:
        gen_cfg["responseMimeType"] = response_mime_type

    payload: dict = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": gen_cfg,
    }
    if system_prompt:
        payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}

    try:
        data, model = _post_generate_content(payload, key, timeout=20)
        if not data or not model:
            return None
        return _extract_text_from_response(data, model)
    except Exception as exc:
        msg = f"Gemini generate_ai_text failed: {exc}"
        log.warning(msg)
        _record_error(msg)
    return None


def embed_batch_with_llm(texts: list[str], dimensions: int = 384) -> list[list[float]]:
    """Batch-embed texts via Gemini batchEmbedContents; raises EmbeddingProviderError on any failure."""
    key = _api_key()
    if not key:
        raise EmbeddingProviderError("LLM_API_KEY is not configured for Gemini embeddings.")
    if not texts:
        return []

    embed_model = _configured_embed_model()
    discovered_embeds = discover_gemini_models().get("embed_models") or []
    if discovered_embeds and embed_model not in discovered_embeds:
        embed_model = discovered_embeds[0]

    results: list[list[float]] = []
    batch_size = 100
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{embed_model}:batchEmbedContents"

    for i in range(0, len(texts), batch_size):
        chunk = texts[i : i + batch_size]
        payload = {
            "requests": [
                {
                    "model": f"models/{embed_model}",
                    "content": {"parts": [{"text": t}]},
                    "outputDimensionality": dimensions,
                }
                for t in chunk
            ]
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="ignore")[:200]
            except Exception:
                pass
            msg = f"Gemini batchEmbedContents HTTP {exc.code} on {embed_model}: {detail or exc.reason}"
            _record_error(msg)
            raise EmbeddingProviderError(msg) from exc
        except Exception as exc:
            msg = f"Gemini batchEmbedContents failed on {embed_model}: {exc}"
            _record_error(msg)
            raise EmbeddingProviderError(msg) from exc

        embeddings = data.get("embeddings") or []
        if len(embeddings) != len(chunk):
            msg = f"Gemini batchEmbedContents returned {len(embeddings)} vectors for {len(chunk)} inputs"
            _record_error(msg)
            raise EmbeddingProviderError(msg)

        for emb in embeddings:
            values = emb.get("values")
            if not isinstance(values, list) or len(values) != dimensions:
                msg = f"Gemini embedding dimension mismatch: expected {dimensions}, got {len(values) if isinstance(values, list) else 'none'}"
                _record_error(msg)
                raise EmbeddingProviderError(msg)
            results.append([float(v) for v in values])

    with _state_lock:
        _health_state["embedding_model_resolved"] = embed_model
    _clear_error()
    return results


def embed_with_llm(text: str, dimensions: int = 384) -> list[float]:
    """Embed a single text using Gemini batchEmbedContents; raises EmbeddingProviderError on failure."""
    return embed_batch_with_llm([text], dimensions=dimensions)[0]


async def async_generate_ai_text(
    prompt: str, system_prompt: str = "", response_mime_type: Optional[str] = None
) -> Optional[str]:
    """Non-blocking async wrapper around generate_ai_text for async FastAPI routes."""
    return await asyncio.to_thread(generate_ai_text, prompt, system_prompt, response_mime_type)


async def async_embed_batch_with_llm(texts: list[str], dimensions: int = 384) -> list[list[float]]:
    """Non-blocking async wrapper around embed_batch_with_llm for async FastAPI routes."""
    return await asyncio.to_thread(embed_batch_with_llm, texts, dimensions)


def call_gemini_with_tools(
    contents: list[dict],
    function_declarations: list[dict],
    system_prompt: str = "",
) -> Optional[list[dict]]:
    """Call Gemini generateContent with native functionDeclarations for agentic tool calling."""
    key = _api_key()
    if not key:
        return None

    payload: dict = {
        "contents": contents,
        "tools": [{"functionDeclarations": function_declarations}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": _max_output_tokens()},
    }
    if system_prompt:
        payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}

    try:
        data, model = _post_generate_content(payload, key, timeout=25)
        if not data or not model:
            return None
        prompt_feedback = data.get("promptFeedback") or {}
        if prompt_feedback.get("blockReason"):
            _record_error(f"Gemini tool-calling prompt blocked: {prompt_feedback.get('blockReason')}")
            return None
        candidates = data.get("candidates") or []
        if not candidates:
            _record_error(f"Gemini model {model} returned no candidates during tool calling")
            return None
        parts = candidates[0].get("content", {}).get("parts") or []
        non_thought_parts = [p for p in parts if not p.get("thought")]
        if not non_thought_parts:
            _record_error(f"Gemini model {model} returned thinking-only/empty parts during tool calling")
            return None
        _clear_error()
        return non_thought_parts
    except Exception as exc:
        msg = f"Gemini function-calling failed: {exc}"
        log.warning(msg)
        _record_error(msg)
    return None


def get_ai_health_state() -> dict:
    """Return current LLM configuration, resolved models, and last recorded error."""
    configured = llm_is_configured()
    discovered = discover_gemini_models() if configured else {"chat_models": [], "embed_models": []}
    with _state_lock:
        resolved_chat = _health_state["model_resolved"]
        resolved_embed = _health_state["embedding_model_resolved"]
        last_error = _health_state["last_error"]
        last_error_at = _health_state["last_error_at"]

    if not resolved_chat and configured:
        candidates = _chat_models()
        resolved_chat = candidates[0] if candidates else _DEFAULT_PRIMARY_MODEL
    if not resolved_embed:
        resolved_embed = _configured_embed_model() if configured else "local-hash-384"

    return {
        "key_configured": configured,
        "model_resolved": resolved_chat if configured else "deterministic-fallback",
        "fallback_models": _configured_chat_models()[1:],
        "embedding_model": resolved_embed,
        "models_discovered": len(discovered.get("chat_models") or []),
        "last_error": last_error,
        "last_error_at": last_error_at,
    }
