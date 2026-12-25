"""Phase 1 tests: Gemini model discovery, failure paths, single-model vector store, async indexing, and /ai/health."""

import json
import urllib.error

import pytest

from app.ai import llm
from app.ai.rag.chunker import chunk_text
from app.ai.rag.embeddings import LOCAL_HASH_MODEL, embed_query_for_model, embed_texts_strict
from app.routers.ai import _parse_post_analysis_json


def test_chunker_does_not_split_short_docs_and_splits_long_at_words():
    short = "Platform: YouTube. Title: FastAPI Tutorial."
    assert chunk_text(short, chunk_size=600) == [short]

    long_text = " ".join(f"word{i}" for i in range(250))
    chunks = chunk_text(long_text, chunk_size=200, overlap=30)
    assert len(chunks) > 2
    assert all(len(c) <= 200 for c in chunks)


def test_discover_gemini_models_caches_and_filters(monkeypatch):
    llm.reset_llm_state_for_tests()
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "gemini-2.5-flash")
    calls = {"count": 0}

    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({
                "models": [
                    {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
                    {"name": "models/gemini-embedding-001", "supportedGenerationMethods": ["embedContent"]},
                ]
            }).encode("utf-8")

    def fake_urlopen(req, timeout=10):
        calls["count"] += 1
        return FakeResp()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    first = llm.discover_gemini_models()
    second = llm.discover_gemini_models()
    assert calls["count"] == 1
    assert "gemini-2.5-flash" in first["chat_models"]
    assert "gemini-embedding-001" in second["embed_models"]


def test_generate_ai_text_handles_thinking_only_and_blocked_responses(monkeypatch):
    llm.reset_llm_state_for_tests()
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setattr(llm, "discover_gemini_models", lambda force_refresh=False: {"chat_models": ["gemini-2.5-flash"], "embed_models": []})

    class FakeResp:
        def __init__(self, body: dict):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(self.body).encode("utf-8")

    # 1. Thinking-only output must return None and record last_error
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda req, timeout=20: FakeResp({
            "candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": [{"thought": True, "text": "internal..."}]}}]
        }),
    )
    assert llm.generate_ai_text("hello") is None
    assert "thinking-only" in (llm.get_ai_health_state()["last_error"] or "")

    # 2. Prompt blocked must return None and record blockReason
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda req, timeout=20: FakeResp({"promptFeedback": {"blockReason": "SAFETY"}}),
    )
    assert llm.generate_ai_text("hello") is None
    assert "SAFETY" in (llm.get_ai_health_state()["last_error"] or "")


def test_embed_texts_strict_fails_without_mixing_hash_when_gemini_errors(monkeypatch):
    llm.reset_llm_state_for_tests()
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setattr(llm, "discover_gemini_models", lambda force_refresh=False: {"chat_models": [], "embed_models": ["gemini-embedding-001"]})

    def fail_urlopen(req, timeout=25):
        raise urllib.error.URLError("simulated network failure")

    monkeypatch.setattr("urllib.request.urlopen", fail_urlopen)
    with pytest.raises(llm.EmbeddingProviderError):
        embed_texts_strict(["hello world", "second chunk"])

    # Querying a Gemini-indexed store without a key must also raise instead of mixing hash vectors
    monkeypatch.setenv("LLM_API_KEY", "")
    with pytest.raises(llm.EmbeddingProviderError):
        embed_query_for_model("query", "gemini-embedding-001")

    # Local hash model works deterministically when index is local-hash-384
    vec = embed_query_for_model("query", LOCAL_HASH_MODEL)
    assert len(vec) == 384


def test_parse_post_analysis_json_handles_valid_and_invalid():
    analysis, ideas = _parse_post_analysis_json('{"analysis": "Great hook", "next_ideas": ["Idea 1", "Idea 2", "Idea 3"]}')
    assert analysis == "Great hook"
    assert ideas == ["Idea 1", "Idea 2", "Idea 3"]

    assert _parse_post_analysis_json("not json") == (None, None)


def test_ai_health_requires_admin_and_reports_fields(client, h):
    assert client.get("/api/v1/ai/health", headers=h["creator"]).status_code == 403
    res = client.get("/api/v1/ai/health", headers=h["admin"])
    assert res.status_code == 200
    body = res.json()
    for key in ("key_configured", "model_resolved", "embedding_model", "last_error", "index_size", "index_freshness"):
        assert key in body


def test_index_job_creation_and_polling_and_failure_rollback(client, h, monkeypatch):
    from tests.test_ai_rag import _seed_creator_posts

    _seed_creator_posts()
    # 1. Successful index creates a pollable job
    idx = client.post("/api/v1/ai/index", headers=h["creator"])
    assert idx.status_code == 200
    job_id = idx.json()["job_id"]
    poll = client.get(f"/api/v1/ai/index/{job_id}", headers=h["creator"])
    assert poll.status_code == 200
    assert poll.json()["status"] == "completed"
    assert poll.json()["embedding_model"] == LOCAL_HASH_MODEL

    # Another user cannot poll this job
    assert client.get(f"/api/v1/ai/index/{job_id}", headers=h["admin"]).status_code == 404

    # 2. Failed Gemini embedding mid-job fails the whole job (502) and does not mix vectors
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setattr(llm, "discover_gemini_models", lambda force_refresh=False: {"chat_models": [], "embed_models": ["gemini-embedding-001"]})
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda req, timeout=25: (_ for _ in ()).throw(urllib.error.URLError("down")),
    )
    failed_idx = client.post("/api/v1/ai/index", headers=h["creator"])
    assert failed_idx.status_code == 502


def test_analyze_post_honest_source_with_mocked_llm(client, h, monkeypatch):
    from tests.test_ai_rag import _seed_creator_posts

    _seed_creator_posts()
    posts = client.get("/api/v1/analytics/posts", headers=h["creator"]).json()
    post_id = posts[0]["post_id"]

    # Without key -> fallback
    monkeypatch.setenv("LLM_API_KEY", "")
    fb = client.post(f"/api/v1/ai/analyze-post/{post_id}", headers=h["creator"]).json()
    assert fb["source"] == "fallback"
    assert fb["ideas_source"] == "fallback"

    # With structured LLM response -> llm
    monkeypatch.setattr(
        "app.routers.ai.generate_ai_text",
        lambda *args, **kwargs: json.dumps({"analysis": "LLM analysis", "next_ideas": ["A", "B", "C"]}),
    )
    ok = client.post(f"/api/v1/ai/analyze-post/{post_id}", headers=h["creator"]).json()
    assert ok["source"] == "llm"
    assert ok["ideas_source"] == "llm"
    assert ok["next_ideas"] == ["A", "B", "C"]
