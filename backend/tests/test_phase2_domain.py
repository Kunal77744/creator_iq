"""Phase 2 tests: connected campaigns, agency consent, verification, tenant isolation, admin moderation, MCP auth."""

import pytest

from app.ai.mcp.server import _authenticate_mcp_user
from app.security import create_access_token
from .conftest import auth, register


def test_mcp_server_rejects_missing_or_invalid_token(monkeypatch):
    """Verify MCP authentication rejects missing or tampered tokens."""
    monkeypatch.delenv("CREATORIQ_MCP_TOKEN", raising=False)
    with pytest.raises(PermissionError):
        _authenticate_mcp_user(None)
    with pytest.raises(PermissionError):
        _authenticate_mcp_user("not-a-valid-jwt")

    # Validly signed token for nonexistent/DB-unreachable check still fails cleanly without DB
    bad_sig = create_access_token(1, "creator") + "tamper"
    with pytest.raises(PermissionError):
        _authenticate_mcp_user(bad_sig)


def test_connected_campaign_flow_and_tenant_isolation(client, h):
    """End-to-end campaign -> invite -> accept -> link post -> payout paid -> RevenueEntry -> agency overview."""
    from tests.test_ai_rag import _seed_creator_posts

    _seed_creator_posts()
    creator_id = client.get("/api/v1/creators/me", headers=h["creator"]).json()["creator_id"]
    posts = client.get("/api/v1/analytics/posts", headers=h["creator"]).json()
    post_id = posts[0]["post_id"]

    # 1. Marketing creates campaign
    c_res = client.post(
        "/api/v1/campaigns",
        json={
            "title": "Q4 Creator Launch",
            "brief": "Publish a deep-dive video on CreatorIQ analytics.",
            "budget_inr": 75000,
            "platforms": ["YouTube"],
            "deliverables": "1 dedicated YouTube video",
        },
        headers=h["marketing"],
    )
    assert c_res.status_code == 201
    campaign_id = c_res.json()["campaign_id"]

    # 2. Unverified marketing account can browse but cannot invite
    assert register(client, email="unverified_mk@example.com", role="marketing_team").status_code == 201
    mk2_h = auth(client, "unverified_mk@example.com", "Pass1234")
    c2 = client.post(
        "/api/v1/campaigns",
        json={"title": "Unverified Camp", "brief": "Test brief for unverified.", "budget_inr": 10000},
        headers=mk2_h,
    )
    assert c2.status_code == 201
    c2_id = c2.json()["campaign_id"]
    assert client.post(
        f"/api/v1/campaigns/{c2_id}/invites",
        json={"creator_id": creator_id, "agreed_rate_inr": 5000},
        headers=mk2_h,
    ).status_code == 403

    # Tenant isolation: mk2 cannot read or modify marketing1's campaign
    assert client.get(f"/api/v1/campaigns/{campaign_id}", headers=mk2_h).status_code == 404
    assert client.patch(f"/api/v1/campaigns/{campaign_id}", json={"title": "Hacked"}, headers=mk2_h).status_code == 404

    # 3. Verified marketing invites creator
    inv = client.post(
        f"/api/v1/campaigns/{campaign_id}/invites",
        json={"creator_id": creator_id, "agreed_rate_inr": 25000},
        headers=h["marketing"],
    )
    assert inv.status_code == 201
    invite_id = inv.json()["invite_id"]

    # 4. Creator accepts invite and links published post
    assert client.post(
        f"/api/v1/campaigns/invites/{invite_id}/respond",
        json={"action": "accept"},
        headers=h["creator"],
    ).status_code == 200
    assert client.post(
        f"/api/v1/campaigns/{campaign_id}/posts",
        json={"post_id": post_id},
        headers=h["creator"],
    ).status_code == 201

    # 5. Campaign performance reflects real post analytics
    detail = client.get(f"/api/v1/campaigns/{campaign_id}", headers=h["marketing"]).json()
    assert detail["performance"]["linked_posts"] == 1
    assert detail["performance"]["total_views"] == posts[0]["views"]

    # 6. Payout marked paid -> automatically creates RevenueEntry for creator
    payout = client.post(
        f"/api/v1/campaigns/{campaign_id}/payouts",
        json={"creator_id": creator_id, "amount_inr": 25000},
        headers=h["marketing"],
    )
    assert payout.status_code == 201
    payout_id = payout.json()["payout_id"]
    paid = client.post(
        f"/api/v1/campaigns/{campaign_id}/payouts/{payout_id}/mark-paid",
        headers=h["marketing"],
    )
    assert paid.status_code == 200
    assert paid.json()["revenue_entry_id"] is not None

    # 7. Agency overview computes real Active Campaigns & Total Revenue for accepted creator
    ag_ov = client.get("/api/v1/agencies/me/overview", headers=h["agency"]).json()
    assert ag_ov["active_campaigns"] >= 1
    assert ag_ov["total_revenue_inr"] >= 25000

    # 8. Role-aware Copilot works for agency, marketing_team, and admin
    for role_key, expected_tool in [
        ("agency", "get_agency_roster_summary"),
        ("marketing", "get_marketing_campaigns_summary"),
        ("admin", "get_admin_platform_stats"),
    ]:
        res = client.post("/api/v1/ai/agent-chat", json={"message": "Give me my summary"}, headers=h[role_key])
        assert res.status_code == 200
        assert expected_tool in res.json()["tools_used"]


def test_admin_moderation_audit_logs_and_health_privacy(client, h):
    """Verify admin moderation, audit log viewer, and that no secrets/passwords are exposed."""
    users = client.get("/api/v1/admin/users", headers=h["admin"]).json()
    assert all("password_hash" not in u and "access_token" not in u for u in users)

    health = client.get("/api/v1/admin/health", headers=h["admin"])
    assert health.status_code == 200
    assert "ai_health" in health.json()

    logs = client.get("/api/v1/admin/audit-logs", headers=h["admin"])
    assert logs.status_code == 200


def test_invite_state_machine_rejects_invalid_transitions(client, h):
    """Verify invite status transitions follow the strict allowlist."""
    creator_id = client.get("/api/v1/creators/me", headers=h["creator"]).json()["creator_id"]
    camp = client.post(
        "/api/v1/campaigns",
        json={"title": "State Machine Camp", "brief": "Verify invite state machine.", "budget_inr": 15000},
        headers=h["marketing"],
    )
    assert camp.status_code == 201
    camp_id = camp.json()["campaign_id"]

    inv = client.post(
        f"/api/v1/campaigns/{camp_id}/invites",
        json={"creator_id": creator_id, "agreed_rate_inr": 5000},
        headers=h["marketing"],
    )
    assert inv.status_code == 201
    invite_id = inv.json()["invite_id"]

    # pending -> completed is invalid
    res = client.post(
        f"/api/v1/campaigns/invites/{invite_id}/respond",
        json={"action": "complete"},
        headers=h["creator"],
    )
    assert res.status_code == 400

    # pending -> accepted -> completed is valid
    assert client.post(
        f"/api/v1/campaigns/invites/{invite_id}/respond",
        json={"action": "accept"},
        headers=h["creator"],
    ).status_code == 200
    assert client.post(
        f"/api/v1/campaigns/invites/{invite_id}/respond",
        json={"action": "complete"},
        headers=h["creator"],
    ).status_code == 200

    # completed -> declined is invalid (terminal state)
    res2 = client.post(
        f"/api/v1/campaigns/invites/{invite_id}/respond",
        json={"action": "decline"},
        headers=h["creator"],
    )
    assert res2.status_code == 400


def test_mark_payout_paid_is_idempotent(client, h):
    """Verify repeated mark-paid calls do not create duplicate RevenueEntry rows."""
    creator_id = client.get("/api/v1/creators/me", headers=h["creator"]).json()["creator_id"]
    camp = client.post(
        "/api/v1/campaigns",
        json={"title": "Payout Idempotency Camp", "brief": "Verify idempotent mark-paid.", "budget_inr": 20000},
        headers=h["marketing"],
    )
    assert camp.status_code == 201
    camp_id = camp.json()["campaign_id"]

    inv = client.post(
        f"/api/v1/campaigns/{camp_id}/invites",
        json={"creator_id": creator_id, "agreed_rate_inr": 10000},
        headers=h["marketing"],
    )
    assert inv.status_code == 201
    assert client.post(
        f"/api/v1/campaigns/invites/{inv.json()['invite_id']}/respond",
        json={"action": "accept"},
        headers=h["creator"],
    ).status_code == 200

    payout = client.post(
        f"/api/v1/campaigns/{camp_id}/payouts",
        json={"creator_id": creator_id, "amount_inr": 10000},
        headers=h["marketing"],
    )
    assert payout.status_code == 201
    payout_id = payout.json()["payout_id"]

    first = client.post(f"/api/v1/campaigns/{camp_id}/payouts/{payout_id}/mark-paid", headers=h["marketing"])
    second = client.post(f"/api/v1/campaigns/{camp_id}/payouts/{payout_id}/mark-paid", headers=h["marketing"])
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["revenue_entry_id"] == second.json()["revenue_entry_id"]

    entries = client.get("/api/v1/revenue", headers=h["creator"]).json()["entries"]
    matching = [e for e in entries if e["revenue_id"] == first.json()["revenue_entry_id"]]
    assert len(matching) == 1
