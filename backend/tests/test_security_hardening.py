"""TDD RED Phase: Security & validation hardening tests."""
from app.main import app


def test_instagram_sync_fails_cleanly_without_hardcoded_key(client, h, monkeypatch):
    """Verify Instagram sync returns 503 when RAPIDAPI_KEY is not configured."""
    monkeypatch.setattr("app.services.instagram.RAPIDAPI_KEY", "")
    r = client.post("/api/v1/analytics/instagram/sync", json={"username": "testuser"}, headers=h["creator"])
    assert r.status_code == 503


def test_cors_does_not_allow_wildcard_with_credentials():
    """Verify CORS middleware does not configure a wildcard '*' origin."""
    cors_mw = [m for m in app.user_middleware if m.cls.__name__ == "CORSMiddleware"]
    assert len(cors_mw) == 1
    origins = cors_mw[0].kwargs.get("allow_origins", [])
    assert "*" not in origins


def test_revenue_rejects_invalid_source_or_status_with_422(client, h):
    """Verify revenue creation rejects invalid source or status enum values with 422."""
    r1 = client.post(
        "/api/v1/revenue",
        json={"source": "crypto_scam", "title": "Bad Source", "amount": 500},
        headers=h["creator"],
    )
    assert r1.status_code == 422

    r2 = client.post(
        "/api/v1/revenue",
        json={"source": "sponsorship", "title": "Bad Status", "amount": 500, "status": "cancelled"},
        headers=h["creator"],
    )
    assert r2.status_code == 422


def test_linkedin_callback_invalid_state_returns_401_not_500(client):
    """Verify LinkedIn OAuth callback rejects malformed state JWTs with 401."""
    r = client.get("/api/v1/auth/linkedin/callback?code=abc&state=not-a-jwt", follow_redirects=False)
    assert r.status_code == 401


def test_rate_limit_blocks_excess_requests_with_429(monkeypatch):
    """Verify in-memory rate limiting raises HTTP 429 once the request limit is exceeded."""
    import pytest
    from fastapi import HTTPException
    from app.core import rate_limit as rl

    monkeypatch.setenv("DISABLE_RATE_LIMIT", "0")
    monkeypatch.setattr(rl, "get_redis_client", lambda: None)
    rl.reset_rate_limits()

    for _ in range(3):
        rl.check_rate_limit("test:127.0.0.1", limit=3, window_seconds=60)

    with pytest.raises(HTTPException) as exc:
        rl.check_rate_limit("test:127.0.0.1", limit=3, window_seconds=60)
    assert exc.value.status_code == 429
    rl.reset_rate_limits()


def test_marketing_overview_blocks_creator_role(client, h):
    """Verify creator and agency roles cannot access global marketing overview."""
    assert client.get("/api/v1/analytics/marketing/overview", headers=h["creator"]).status_code == 403
    assert client.get("/api/v1/analytics/marketing/overview", headers=h["agency"]).status_code == 403


def test_csv_export_neutralizes_formula_injection(client, h):
    """Verify CSV export prefixes leading formula characters to prevent spreadsheet injection."""
    r_add = client.post(
        "/api/v1/revenue",
        json={"source": "sponsorship", "title": "=CMD|' /C calc'!A0", "amount": 1000},
        headers=h["creator"],
    )
    assert r_add.status_code == 201
    r_csv = client.get("/api/v1/reports/export?report_type=revenue", headers=h["creator"])
    assert r_csv.status_code == 200
    assert "'=CMD|" in r_csv.text


def test_oauth_token_encryption_roundtrip_and_linkedin_storage(client, h):
    """Verify OAuth tokens are encrypted at rest in DB, decrypt cleanly, and store token_expires_at."""
    from app.core.crypto import decrypt_token, encrypt_token
    from app.database import SessionLocal
    from app.models import Creator, SocialAccount
    from app.services.linkedin import sync_linkedin_to_db

    raw = "li-secret-access-token-123"
    enc = encrypt_token(raw)
    assert enc != raw
    assert decrypt_token(enc) == raw
    # Legacy plaintext values degrade gracefully without raising
    assert decrypt_token("legacy-plain-token") == "legacy-plain-token"

    me = client.get("/api/v1/creators/me", headers=h["creator"]).json()
    with SessionLocal() as db:
        creator = db.get(Creator, me["creator_id"])
        acc = sync_linkedin_to_db(
            creator.creator_id,
            {"sub": "sub_123", "name": "Test LinkedIn"},
            raw,
            3600,
            db,
            refresh_token="li-refresh-456",
        )
        stored = db.get(SocialAccount, acc.account_id)
        assert stored.access_token != raw
        assert stored.refresh_token != "li-refresh-456"
        assert decrypt_token(stored.access_token) == raw
        assert decrypt_token(stored.refresh_token) == "li-refresh-456"
        assert stored.token_expires_at is not None


def test_signup_fail_closed_for_agency_and_marketing_and_duplicate_returns_409(client):
    """Verify agency and marketing_team signups start unverified and duplicate emails return 409."""
    from .conftest import register

    r_creator = register(client, email="creator_new@example.com", role="creator")
    assert r_creator.status_code == 201
    assert r_creator.json()["is_verified"] is True

    r_agency = register(client, email="agency_new@example.com", role="agency")
    assert r_agency.status_code == 201
    assert r_agency.json()["is_verified"] is False

    r_mkt = register(client, email="mkt_new@example.com", role="marketing_team")
    assert r_mkt.status_code == 201
    assert r_mkt.json()["is_verified"] is False

    dup = register(client, email="agency_new@example.com", role="agency")
    assert dup.status_code == 409


def test_rate_limiter_uses_atomic_lua_and_caps_memory_buckets(monkeypatch):
    """Verify Redis rate limiter invokes atomic Lua eval and in-memory fallback stays bounded."""
    from app.core import rate_limit as rl

    monkeypatch.setenv("DISABLE_RATE_LIMIT", "0")
    calls = []

    class FakeRedis:
        def eval(self, script, numkeys, key, ttl):
            calls.append((script, numkeys, key, ttl))
            return 1

    monkeypatch.setattr(rl, "get_redis_client", lambda: FakeRedis())
    rl.check_rate_limit("login:1.2.3.4", limit=5, window_seconds=60)
    assert len(calls) == 1
    assert "INCR" in calls[0][0] and "EXPIRE" in calls[0][0]

    monkeypatch.setattr(rl, "get_redis_client", lambda: None)
    monkeypatch.setattr(rl, "_MAX_MEMORY_BUCKETS", 5)
    rl.reset_rate_limits()
    for i in range(10):
        rl.check_rate_limit(f"ip:{i}", limit=5, window_seconds=60)
    assert len(rl._memory_buckets) <= 5
    rl.reset_rate_limits()


def test_llm_sends_api_key_in_header_not_url(monkeypatch):
    """Verify Gemini requests pass x-goog-api-key header instead of ?key= query string."""
    import json
    from app.ai import llm

    llm.reset_llm_state_for_tests()
    monkeypatch.setenv("LLM_API_KEY", "test-gemini-secret-key")
    seen_reqs = []

    class FakeResp:
        def __init__(self, payload):
            self._payload = payload

        def read(self):
            return json.dumps(self._payload).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(req, timeout=10):
        seen_reqs.append((req.full_url, dict(req.header_items())))
        if req.full_url.endswith("/models"):
            return FakeResp({"models": [{"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]}]})
        return FakeResp({"candidates": [{"content": {"parts": [{"text": "ok"}]}, "finishReason": "STOP"}]})

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    out = llm.generate_ai_text("hello")
    assert out == "ok"
    assert len(seen_reqs) >= 2
    for url, headers in seen_reqs:
        assert "?key=" not in url
        assert headers.get("X-goog-api-key") == "test-gemini-secret-key"
    llm.reset_llm_state_for_tests()
