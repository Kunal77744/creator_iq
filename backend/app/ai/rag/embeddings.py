"""Vector embedding helpers enforcing single-model consistency per index/query."""

import hashlib
import math
import re

from ..llm import (
    EmbeddingProviderError,
    _configured_embed_model,
    embed_batch_with_llm,
    llm_is_configured,
)

EMBEDDING_DIM = 384
LOCAL_HASH_MODEL = "local-hash-384"


def active_embedding_model() -> str:
    """Return the single embedding model identifier active for the current configuration."""
    return _configured_embed_model() if llm_is_configured() else LOCAL_HASH_MODEL


def _local_hash_embed(text: str) -> list[float]:
    """Generate a deterministic 384-dim feature-hashing vector for offline/no-key mode."""
    vec = [0.0] * EMBEDDING_DIM
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    if not tokens:
        return vec

    features = list(tokens)
    for tok in tokens:
        if len(tok) >= 3:
            features.extend(tok[i : i + 3] for i in range(len(tok) - 2))

    for feat in features:
        digest = hashlib.sha256(feat.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "little") % EMBEDDING_DIM
        sign = 1.0 if (digest[4] % 2 == 0) else -1.0
        vec[idx] += sign

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec


def embed_texts_strict(texts: list[str]) -> tuple[list[list[float]], str]:
    """Embed a batch of texts using ONE consistent model; never mixes Gemini and hash vectors."""
    if not texts:
        return [], active_embedding_model()

    if llm_is_configured():
        model = _configured_embed_model()
        vectors = embed_batch_with_llm(texts, dimensions=EMBEDDING_DIM)
        return vectors, model

    return [_local_hash_embed(t) for t in texts], LOCAL_HASH_MODEL


def embed_query_for_model(query: str, target_model: str) -> list[float]:
    """Embed a search query using the exact same model that produced the stored index."""
    if target_model == LOCAL_HASH_MODEL:
        return _local_hash_embed(query)
    if not llm_is_configured():
        raise EmbeddingProviderError(
            f"Index uses '{target_model}', but LLM_API_KEY is not configured to embed the query."
        )
    return embed_batch_with_llm([query], dimensions=EMBEDDING_DIM)[0]


def embed_text(text: str) -> list[float]:
    """Embed a single string strictly with the active embedding model."""
    vectors, _ = embed_texts_strict([text or ""])
    return vectors[0]
