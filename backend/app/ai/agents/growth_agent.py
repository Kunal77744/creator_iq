"""Role-aware Growth Agent combining Gemini native function calling with a rule-based fallback."""

from sqlalchemy.orm import Session

from ...models import User
from ...roles import ADMIN, AGENCY, CREATOR, MARKETING_TEAM
from ..llm import call_gemini_with_tools, llm_is_configured
from .tools import (
    calculate_sponsorship_rate,
    get_admin_platform_stats,
    get_agency_roster_summary,
    get_channel_kpis,
    get_marketing_campaigns_summary,
    get_revenue_summary,
    query_content_analytics_sql,
    search_creator_content_rag,
)

CREATOR_TOOLS = [
    {
        "name": "get_channel_kpis",
        "description": "Fetch live channel KPIs (followers, total views, posts count, avg engagement rate) for the creator.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "get_revenue_summary",
        "description": "Fetch the creator's revenue and sponsorship payout summary (total, paid, pending in INR).",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "calculate_sponsorship_rate",
        "description": "Calculate recommended brand sponsorship deal pricing in INR from live followers and engagement.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "query_content_analytics_sql",
        "description": "Run an exact SQL ranking query over the creator's posts (views, engagement_rate, likes, comments, shares).",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "sort_by": {"type": "STRING", "description": "views, engagement_rate, likes, comments, or shares"},
                "limit": {"type": "INTEGER", "description": "Number of posts (1-20)"},
                "platform": {"type": "STRING", "description": "Optional platform filter"},
            },
        },
    },
    {
        "name": "search_creator_content_rag",
        "description": "Semantic vector search over the creator's indexed posts, transcripts, and YouTube comments.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {"type": "STRING", "description": "Semantic search query"},
                "chunk_type": {"type": "STRING", "description": "Optional 'post' or 'comments'"},
            },
            "required": ["query"],
        },
    },
]

AGENCY_TOOLS = [
    {
        "name": "get_agency_roster_summary",
        "description": "Fetch aggregated KPIs and settled earnings for creators who accepted this agency's link request.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
]

MARKETING_TOOLS = [
    {
        "name": "get_marketing_campaigns_summary",
        "description": "Fetch campaigns owned by this marketing user with invite counts, linked posts, and computed views.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
]

ADMIN_TOOLS = [
    {
        "name": "get_admin_platform_stats",
        "description": "Fetch platform-wide user, campaign, failed job counts, and AI health status.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
]

TOOLS_BY_ROLE = {
    CREATOR: CREATOR_TOOLS,
    AGENCY: AGENCY_TOOLS,
    MARKETING_TEAM: MARKETING_TOOLS,
    ADMIN: ADMIN_TOOLS,
}


def _execute_tool(db: Session, user_id: int, role: str, name: str, args: dict, message: str):
    """Dispatch a tool call strictly scoped to the authenticated user_id and role."""
    allowed = {t["name"] for t in TOOLS_BY_ROLE.get(role, CREATOR_TOOLS)}
    if name not in allowed:
        return {"error": f"Tool '{name}' is not permitted for role '{role}'"}

    if name == "get_channel_kpis":
        return get_channel_kpis(db, user_id)
    if name == "get_revenue_summary":
        return get_revenue_summary(db, user_id)
    if name == "calculate_sponsorship_rate":
        return calculate_sponsorship_rate(db, user_id)
    if name == "query_content_analytics_sql":
        return query_content_analytics_sql(
            db,
            user_id,
            sort_by=str(args.get("sort_by") or "views"),
            limit=int(args.get("limit") or 5),
            platform=args.get("platform"),
        )
    if name == "search_creator_content_rag":
        return search_creator_content_rag(
            db,
            user_id,
            str(args.get("query") or message),
            chunk_type=args.get("chunk_type"),
        )
    if name == "get_agency_roster_summary":
        return get_agency_roster_summary(db, user_id)
    if name == "get_marketing_campaigns_summary":
        return get_marketing_campaigns_summary(db, user_id)
    if name == "get_admin_platform_stats":
        return get_admin_platform_stats(db)
    return {"error": f"Unknown tool: {name}"}


def _run_llm_function_calling(db: Session, user_id: int, role: str, message: str) -> dict | None:
    """Run up to 4 Gemini tool-calling turns scoped to the authenticated user's role."""
    if not llm_is_configured():
        return None

    decls = TOOLS_BY_ROLE.get(role, CREATOR_TOOLS)
    system_prompt = (
        f"You are CreatorIQ AI Copilot assisting a '{role}' user. "
        "Always call the provided role-scoped tools before answering and never invent numbers."
    )
    contents: list[dict] = [{"role": "user", "parts": [{"text": message}]}]
    tools_used: list[str] = []
    citations: list[dict] = []

    for _ in range(4):
        parts = call_gemini_with_tools(contents, decls, system_prompt=system_prompt)
        if not parts:
            return None

        fn_calls = [p["functionCall"] for p in parts if "functionCall" in p]
        if fn_calls:
            contents.append({"role": "model", "parts": parts})
            response_parts: list[dict] = []
            for fc in fn_calls:
                name = fc.get("name", "")
                args = fc.get("args") or {}
                if name and name not in tools_used:
                    tools_used.append(name)
                result = _execute_tool(db, user_id, role, name, args, message)
                if name in ("search_creator_content_rag", "query_content_analytics_sql") and isinstance(result, list):
                    citations = result
                response_parts.append({"functionResponse": {"name": name, "response": {"result": result}}})
            contents.append({"role": "user", "parts": response_parts})
            continue

        text = "".join(p.get("text", "") for p in parts).strip()
        if text:
            return {
                "reply": text,
                "tools_used": tools_used,
                "citations": citations,
                "role": role,
                "source": "llm_function_calling",
            }
        return None

    return None


def run_growth_agent(db: Session, user_id: int, message: str, role: str | None = None) -> dict:
    """Role-aware Growth Agent: Gemini function calling with deterministic role-scoped fallback."""
    if role is None:
        user = db.get(User, user_id)
        role = user.role if user else CREATOR

    llm_result = _run_llm_function_calling(db, user_id, role, message)
    if llm_result is not None:
        return llm_result

    if role == AGENCY:
        data = get_agency_roster_summary(db, user_id)
        return {
            "reply": (
                f"**Agency Roster Summary:** {data['accepted_creators']} accepted creators, "
                f"{data['total_followers']:,} total followers, {data['total_views']:,} total views, "
                f"₹{data['settled_revenue_inr']:,.0f} settled creator revenue."
            ),
            "tools_used": ["get_agency_roster_summary"],
            "citations": [],
            "role": role,
            "source": "rule_based_fallback",
        }

    if role == MARKETING_TEAM:
        data = get_marketing_campaigns_summary(db, user_id)
        return {
            "reply": (
                f"**Marketing Campaigns Summary:** {data['total_campaigns']} campaigns "
                f"({data['active_campaigns']} active), {data['total_views']:,} total attributed views."
            ),
            "tools_used": ["get_marketing_campaigns_summary"],
            "citations": [],
            "role": role,
            "source": "rule_based_fallback",
        }

    if role == ADMIN:
        data = get_admin_platform_stats(db)
        return {
            "reply": (
                f"**Platform Admin Summary:** {data['users_count']} users, "
                f"{data['campaigns_count']} campaigns, {data['failed_index_jobs']} failed index jobs, "
                f"AI model: {data['ai_health']['model_resolved']}."
            ),
            "tools_used": ["get_admin_platform_stats"],
            "citations": [],
            "role": role,
            "source": "rule_based_fallback",
        }

    # Creator role fallback
    q = message.lower()
    tools_used: list[str] = []
    sections: list[str] = []
    citations: list[dict] = []

    want_kpis = any(w in q for w in ("kpi", "follower", "subscriber", "channel", "overview", "growth", "summary"))
    want_rev = any(w in q for w in ("revenue", "money", "earn", "income", "payout", "summary"))
    want_sponsor = any(w in q for w in ("sponsor", "rate", "price", "brand", "deal", "charge"))
    want_sql_rank = any(w in q for w in ("highest", "top", "best", "most", "rank")) and any(
        m in q for m in ("view", "engagement", "like", "comment", "share", "video", "post")
    )
    want_rag = not want_sql_rank and any(
        w in q for w in ("video", "post", "content", "topic", "comment", "audience", "feedback", "idea", "ask", "question")
    )

    if not (want_kpis or want_rev or want_sponsor or want_sql_rank or want_rag):
        want_kpis = want_rag = True

    if want_kpis:
        tools_used.append("get_channel_kpis")
        kpis = get_channel_kpis(db, user_id)
        sections.append(
            f"**Channel KPIs:** {kpis['followers']:,} followers, {kpis['total_views']:,} total views, "
            f"{kpis['total_posts']} posts, {kpis['avg_engagement_rate']}% avg engagement."
        )

    if want_rev:
        tools_used.append("get_revenue_summary")
        rev = get_revenue_summary(db, user_id)
        sections.append(
            f"**Revenue Summary:** ₹{rev['total_inr']:,.0f} total across {rev['deals_count']} entries "
            f"(₹{rev['paid_inr']:,.0f} paid, ₹{rev['pending_inr']:,.0f} pending)."
        )

    if want_sponsor:
        tools_used.append("calculate_sponsorship_rate")
        sp = calculate_sponsorship_rate(db, user_id)
        sections.append(
            f"**Recommended Sponsorship Rate:** ₹{sp['recommended_rate_inr']:,.0f} "
            f"(range ₹{sp['range_min_inr']:,.0f} – ₹{sp['range_max_inr']:,.0f}; based on {sp['basis']})."
        )

    if want_sql_rank:
        tools_used.append("query_content_analytics_sql")
        sort_by = "engagement_rate" if "engagement" in q and "view" not in q else "views"
        hits = query_content_analytics_sql(db, user_id, sort_by=sort_by, limit=4)
        citations = hits
        if hits:
            top = hits[0]
            sections.append(
                f"**Top Ranked Content ({sort_by}):** [{top['platform']}] {top['title']} "
                f"({top['views']:,} views, {top['engagement_rate']}% engagement)."
            )
        else:
            sections.append("**Top Ranked Content:** No synced posts found yet.")

    if want_rag:
        tools_used.append("search_creator_content_rag")
        hits = search_creator_content_rag(db, user_id, message)
        citations = hits
        if hits:
            top = hits[0]
            if top.get("chunk_type") == "comments":
                sections.append(f"**Audience Comment Insights ({top['title']}):** {top['chunk_text'][:220]}")
            else:
                sections.append(
                    f"**Relevant Content:** [{top['platform']}] {top['title']} "
                    f"({top['views']:,} views, {top['engagement_rate']}% engagement)."
                )
        else:
            sections.append("**Content Search:** No indexed posts yet — click 'Index Content' to enable RAG search.")

    return {
        "reply": "\n\n".join(sections),
        "tools_used": tools_used,
        "citations": citations,
        "role": role,
        "source": "rule_based_fallback",
    }
