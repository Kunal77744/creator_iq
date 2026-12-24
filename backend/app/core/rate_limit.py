"""Rate-limiting utilities backed by Redis with a bounded, thread-safe in-memory fallback."""
from collections import defaultdict, deque
import os
import threading
import time

from fastapi import HTTPException, Request, status

from .redis import get_redis_client

# Atomic INCR + conditional EXPIRE so a crash between commands cannot leave a permanent key
_RATE_LIMIT_LUA = """
local count = redis.call("INCR", KEYS[1])
if count == 1 then
    redis.call("EXPIRE", KEYS[1], tonumber(ARGV[1]))
end
return count
"""

# Thread lock and bounded sliding-window buckets used when Redis is unavailable
_MAX_MEMORY_BUCKETS = 10_000
_lock = threading.Lock()
_memory_buckets: dict[str, deque[float]] = defaultdict(deque)


def reset_rate_limits() -> None:
    """Clear in-memory rate-limit buckets (for tests)."""
    with _lock:
        _memory_buckets.clear()


def _prune_memory_buckets(now: float, window_seconds: int) -> None:
    """Evict expired/oldest in-memory buckets when key count reaches _MAX_MEMORY_BUCKETS."""
    stale = [k for k, q in _memory_buckets.items() if not q or now - q[-1] > window_seconds]
    for k in stale:
        del _memory_buckets[k]
    while len(_memory_buckets) >= _MAX_MEMORY_BUCKETS:
        oldest_key = next(iter(_memory_buckets))
        del _memory_buckets[oldest_key]


def check_rate_limit(key: str, limit: int, window_seconds: int) -> None:
    """Enforce a fixed/sliding window rate limit using atomic Redis Lua with bounded in-memory fallback."""
    if os.getenv("DISABLE_RATE_LIMIT") == "1":
        return

    # Try atomic Redis Lua counter first for distributed rate limiting
    client = get_redis_client()
    if client is not None:
        try:
            redis_key = f"rl:{key}"
            count = int(client.eval(_RATE_LIMIT_LUA, 1, redis_key, window_seconds))
            if count > limit:
                raise HTTPException(
                    status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many requests. Please try again shortly.",
                )
            return
        except HTTPException:
            raise
        except Exception:
            pass

    # Fallback to a bounded in-memory sliding window when Redis is unavailable
    now = time.monotonic()
    with _lock:
        if key not in _memory_buckets and len(_memory_buckets) >= _MAX_MEMORY_BUCKETS:
            _prune_memory_buckets(now, window_seconds)
        bucket = _memory_buckets[key]
        while bucket and now - bucket[0] > window_seconds:
            bucket.popleft()
        if len(bucket) >= limit:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please try again shortly.",
            )
        bucket.append(now)


def rate_limit(scope: str, limit: int = 30, window_seconds: int = 60):
    """FastAPI dependency enforcing per-client-IP rate limits."""

    def _dependency(request: Request) -> None:
        ip = request.client.host if request.client else "unknown"
        check_rate_limit(f"{scope}:{ip}", limit=limit, window_seconds=window_seconds)

    return _dependency
