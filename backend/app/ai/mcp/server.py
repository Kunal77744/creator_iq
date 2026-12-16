"""Authenticated Model Context Protocol (MCP) server exposing CreatorIQ agent tools.

Security: Every tool requires a valid CreatorIQ JWT (`auth_token` argument or `CREATORIQ_MCP_TOKEN`
env var). The `user_id` is ALWAYS derived from the verified JWT subject claim, never from
unauthenticated caller input.
"""

import os
from typing import Optional

from mcp.server.fastmcp import FastMCP

from ...database import SessionLocal
from ...models import User
from ...security import decode_access_token
from ..agents import tools as agent_tools

mcp = FastMCP("CreatorIQ")


def _authenticate_mcp_user(auth_token: Optional[str]) -> int:
    """Validate Bearer/JWT token from argument or CREATORIQ_MCP_TOKEN env and return user_id."""
    raw = (auth_token or os.getenv("CREATORIQ_MCP_TOKEN") or "").strip()
    if raw.lower().startswith("bearer "):
        raw = raw[7:].strip()
    if not raw:
        raise PermissionError("Authentication required: pass auth_token or set CREATORIQ_MCP_TOKEN.")
    try:
        payload = decode_access_token(raw)
        user_id = int(payload["sub"])
    except Exception as exc:
        raise PermissionError(f"Invalid or expired MCP auth token: {exc}") from exc

    with SessionLocal() as db:
        user = db.get(User, user_id)
        if not user or not user.is_active:
            raise PermissionError("Authenticated user not found or inactive.")
    return user_id


@mcp.tool()
def get_channel_kpis(auth_token: Optional[str] = None) -> dict:
    """Get live channel KPIs for the authenticated creator."""
    user_id = _authenticate_mcp_user(auth_token)
    with SessionLocal() as db:
        return agent_tools.get_channel_kpis(db, user_id)


@mcp.tool()
def get_revenue_summary(auth_token: Optional[str] = None) -> dict:
    """Get revenue & sponsorship payout summary for the authenticated creator."""
    user_id = _authenticate_mcp_user(auth_token)
    with SessionLocal() as db:
        return agent_tools.get_revenue_summary(db, user_id)


@mcp.tool()
def search_creator_content_rag(query: str, auth_token: Optional[str] = None) -> list[dict]:
    """Search the authenticated creator's indexed content using pgvector cosine similarity."""
    user_id = _authenticate_mcp_user(auth_token)
    with SessionLocal() as db:
        return agent_tools.search_creator_content_rag(db, user_id, query)


@mcp.tool()
def calculate_sponsorship_rate(auth_token: Optional[str] = None) -> dict:
    """Calculate recommended sponsorship deal pricing in INR for the authenticated creator."""
    user_id = _authenticate_mcp_user(auth_token)
    with SessionLocal() as db:
        return agent_tools.calculate_sponsorship_rate(db, user_id)


if __name__ == "__main__":
    mcp.run()
