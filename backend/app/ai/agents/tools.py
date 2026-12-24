"""Database-backed tool functions used by the Growth Agent and the MCP server."""

from typing import Optional

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from ...models import Creator, Post, PostAnalytics, RevenueEntry, SocialAccount
from ..llm import EmbeddingProviderError
from ..rag.retriever import retrieve_similar_chunks


def get_channel_kpis(db: Session, user_id: int) -> dict:
    """Fetch live channel KPIs (followers, total views, posts, avg engagement) for a user."""
    creator = db.scalar(select(Creator).where(Creator.user_id == user_id))
    if not creator:
        return {"connected": False, "followers": 0, "total_views": 0, "total_posts": 0, "avg_engagement_rate": 0.0}

    accounts = db.scalars(
        select(SocialAccount).where(SocialAccount.creator_id == creator.creator_id, SocialAccount.is_active.is_(True))
    ).all()
    if not accounts:
        return {"connected": False, "followers": 0, "total_views": 0, "total_posts": 0, "avg_engagement_rate": 0.0}

    posts = db.scalars(select(Post).where(Post.account_id.in_([a.account_id for a in accounts]))).all()
    rates = [p.analytics.engagement_rate for p in posts if p.analytics and p.analytics.engagement_rate is not None]
    return {
        "connected": True,
        "platforms": [a.platform for a in accounts],
        "followers": sum(a.followers for a in accounts),
        "total_views": sum(a.total_views for a in accounts),
        "total_posts": len(posts),
        "avg_engagement_rate": round(sum(rates) / len(rates), 2) if rates else 0.0,
    }


def get_revenue_summary(db: Session, user_id: int) -> dict:
    """Fetch total, paid, and pending revenue ledger summary for a user."""
    rows = db.scalars(select(RevenueEntry).where(RevenueEntry.user_id == user_id)).all()
    total = sum(r.amount for r in rows)
    paid = sum(r.amount for r in rows if r.status == "paid")
    pending = sum(r.amount for r in rows if r.status != "paid")
    return {
        "total_inr": round(total, 2),
        "paid_inr": round(paid, 2),
        "pending_inr": round(pending, 2),
        "deals_count": len(rows),
    }


def query_content_analytics_sql(
    db: Session,
    user_id: int,
    sort_by: str = "views",
    limit: int = 5,
    platform: Optional[str] = None,
) -> list[dict]:
    """Explicit SQL ranking/aggregation tool for top/best/most questions across creator posts."""
    sort_map = {
        "views": PostAnalytics.views,
        "likes": PostAnalytics.likes,
        "comments": PostAnalytics.comments,
        "shares": PostAnalytics.shares,
        "engagement_rate": PostAnalytics.engagement_rate,
    }
    order_col = sort_map.get(sort_by, PostAnalytics.views)
    safe_limit = max(1, min(int(limit or 5), 20))

    stmt = (
        select(Post, PostAnalytics, SocialAccount.platform)
        .join(PostAnalytics, PostAnalytics.post_id == Post.post_id)
        .join(SocialAccount, SocialAccount.account_id == Post.account_id)
        .join(Creator, Creator.creator_id == SocialAccount.creator_id)
        .where(Creator.user_id == user_id)
    )
    if platform:
        stmt = stmt.where(SocialAccount.platform.ilike(platform.strip()))

    rows = db.execute(stmt.order_by(desc(order_col), desc(PostAnalytics.views)).limit(safe_limit)).all()
    return [
        {
            "post_id": post.post_id,
            "title": post.caption or "Untitled",
            "platform": (plat or "Unknown").capitalize(),
            "content_type": post.content_type or "video",
            "views": analytics.views or 0,
            "likes": analytics.likes or 0,
            "comments": analytics.comments or 0,
            "shares": analytics.shares or 0,
            "engagement_rate": analytics.engagement_rate or 0.0,
        }
        for post, analytics, plat in rows
    ]


def search_creator_content_rag(
    db: Session,
    user_id: int,
    query: str,
    chunk_type: Optional[str] = None,
) -> list[dict]:
    """Semantic vector search over the creator's indexed posts and YouTube comments."""
    try:
        return retrieve_similar_chunks(db, user_id, query, top_k=4, chunk_type=chunk_type)
    except EmbeddingProviderError:
        return []


def calculate_sponsorship_rate(db: Session, user_id: int) -> dict:
    """Estimate fair sponsorship rate in INR from followers, views, and engagement rate."""
    kpis = get_channel_kpis(db, user_id)
    followers = kpis["followers"]
    eng = kpis["avg_engagement_rate"]
    base = max(5000.0, followers * 0.15)
    multiplier = 1.0 + (min(eng, 15.0) / 10.0)
    recommended = round(base * multiplier, 2)
    return {
        "recommended_rate_inr": recommended,
        "range_min_inr": round(recommended * 0.8, 2),
        "range_max_inr": round(recommended * 1.25, 2),
        "basis": f"{followers:,} followers at {eng}% avg engagement",
    }


def get_agency_roster_summary(db: Session, user_id: int) -> dict:
    """Fetch KPIs and earnings strictly for creators who accepted this agency's link request."""
    from ...models import Agency, AgencyCreator

    agency = db.scalar(select(Agency).where(Agency.user_id == user_id))
    if not agency:
        return {"accepted_creators": 0, "total_followers": 0, "total_views": 0, "settled_revenue_inr": 0.0, "creators": []}

    links = db.scalars(
        select(AgencyCreator).where(AgencyCreator.agency_id == agency.agency_id, AgencyCreator.status == "accepted")
    ).all()
    creators_out = []
    total_followers = 0
    total_views = 0
    total_rev = 0.0
    for link in links:
        c = db.get(Creator, link.creator_id)
        if not c:
            continue
        scopes = link.visibility_scopes or ["analytics", "campaigns", "revenue"]
        c_followers = sum(a.followers for a in c.social_accounts if a.is_active) if "analytics" in scopes else 0
        c_views = sum(a.total_views for a in c.social_accounts if a.is_active) if "analytics" in scopes else 0
        total_followers += c_followers
        total_views += c_views
        c_rev = 0.0
        if "revenue" in scopes:
            revs = db.scalars(select(RevenueEntry).where(RevenueEntry.user_id == c.user_id, RevenueEntry.status == "paid")).all()
            c_rev = round(sum(float(r.amount) for r in revs), 2)
            total_rev += c_rev
        creators_out.append({
            "creator_id": c.creator_id,
            "name": c.creator_name or f"Creator #{c.creator_id}",
            "followers": c_followers,
            "views": c_views,
            "settled_revenue_inr": c_rev,
        })
    return {
        "accepted_creators": len(creators_out),
        "total_followers": total_followers,
        "total_views": total_views,
        "settled_revenue_inr": round(total_rev, 2),
        "creators": creators_out,
    }


def get_marketing_campaigns_summary(db: Session, user_id: int) -> dict:
    """Fetch campaigns and computed post performance owned by the authenticated marketing_team user."""
    from ...models import Campaign, CampaignInvite, CampaignPost

    camps = db.scalars(select(Campaign).where(Campaign.marketing_user_id == user_id)).all()
    items = []
    total_views = 0
    for c in camps:
        post_ids = list(db.scalars(select(CampaignPost.post_id).where(CampaignPost.campaign_id == c.campaign_id)).all())
        views = 0
        if post_ids:
            pas = db.scalars(select(PostAnalytics).where(PostAnalytics.post_id.in_(post_ids))).all()
            views = sum(pa.views or 0 for pa in pas)
        total_views += views
        invites_cnt = len(db.scalars(select(CampaignInvite).where(CampaignInvite.campaign_id == c.campaign_id)).all())
        items.append({
            "campaign_id": c.campaign_id,
            "title": c.title,
            "status": c.status,
            "budget_inr": c.budget_inr,
            "invites_count": invites_cnt,
            "linked_posts": len(post_ids),
            "views": views,
        })
    return {"total_campaigns": len(camps), "active_campaigns": sum(1 for c in camps if c.status == "active"), "total_views": total_views, "campaigns": items}


def get_admin_platform_stats(db: Session) -> dict:
    """Fetch platform-wide counts and AI/job health for admin users (no passwords or tokens)."""
    from ...models import AiIndexJob, Campaign, User
    from ..llm import get_ai_health_state

    return {
        "users_count": len(db.scalars(select(User)).all()),
        "campaigns_count": len(db.scalars(select(Campaign)).all()),
        "failed_index_jobs": len(db.scalars(select(AiIndexJob).where(AiIndexJob.status == "failed")).all()),
        "ai_health": get_ai_health_state(),
    }
