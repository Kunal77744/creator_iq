"""Admin-only endpoints for user management, verification, moderation, audit logs, and platform health."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..ai.llm import get_ai_health_state
from ..database import get_db
from ..deps import require_roles
from ..models import (
    Agency,
    AiIndexJob,
    AuditLog,
    Campaign,
    ContentEmbedding,
    Creator,
    Post,
    SocialAccount,
    User,
)
from ..roles import ADMIN, AGENCY, CREATOR
from ..schemas import AdminUserUpdate, UserOut
from ..services.audit import record_audit_log
from .auth import to_user_out

router = APIRouter(prefix="/admin", tags=["Admin"])
admin_only = require_roles(ADMIN)


class ModerationUpdate(BaseModel):
    moderation_status: Literal["approved", "flagged", "removed"]


@router.get("/overview")
def get_admin_overview(db: Session = Depends(get_db), _: User = Depends(admin_only)):
    """Return user growth, platform usage, recent signups, and recent sync activity for admins."""
    users = db.scalars(select(User).order_by(User.created_at.asc())).all()
    accounts = db.scalars(select(SocialAccount)).all()

    growth_map: dict[str, int] = {}
    for u in users:
        day_str = u.created_at.strftime("%d %b")
        growth_map[day_str] = growth_map.get(day_str, 0) + 1

    cumulative = 0
    user_growth = []
    for day_str, count in growth_map.items():
        cumulative += count
        user_growth.append({"d": day_str, "Users": cumulative})

    plat_counts: dict[str, int] = {}
    for a in accounts:
        p = (a.platform or "other").capitalize()
        plat_counts[p] = plat_counts.get(p, 0) + 1
    platform_usage = [{"name": p, "value": count} for p, count in plat_counts.items()]

    recent = sorted(users, key=lambda u: u.created_at, reverse=True)[:5]
    recent_users = [to_user_out(u).model_dump() for u in recent]

    activity = []
    for u in recent[:3]:
        activity.append({
            "text": f"New {u.role.replace('_', ' ')} registered: {u.name}",
            "time": u.created_at.strftime("%d %b %H:%M"),
            "tone": "#22c55e",
        })
    synced_accounts = sorted([a for a in accounts if a.last_synced_at], key=lambda a: a.last_synced_at, reverse=True)[:3]
    for a in synced_accounts:
        activity.append({
            "text": f"{a.platform.capitalize()} data synced for {a.username or a.platform_user_id}",
            "time": a.last_synced_at.strftime("%d %b %H:%M") if a.last_synced_at else "",
            "tone": "#6d4ae8",
        })

    return {
        "user_growth": user_growth,
        "platform_usage": platform_usage,
        "recent_users": recent_users,
        "system_activity": activity,
    }


@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _: User = Depends(admin_only)):
    """List all registered users ordered by user ID (never exposes password_hash or OAuth tokens)."""
    return [to_user_out(u) for u in db.scalars(select(User).order_by(User.user_id))]


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: int, data: AdminUserUpdate, db: Session = Depends(get_db), admin: User = Depends(admin_only)
):
    """Update a user's role, active status, or verification flag; admins cannot modify themselves."""
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
    if user.user_id == admin.user_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="You cannot change your own role or status")

    changes: dict = {}
    if data.role is not None and data.role != user.role:
        changes["role"] = data.role
        user.role = data.role
        if data.role == CREATOR and user.creator is None:
            user.creator = Creator()
        if data.role == AGENCY and user.agency is None:
            user.agency = Agency()
    if data.is_active is not None:
        changes["is_active"] = data.is_active
        user.is_active = data.is_active
    if data.is_verified is not None:
        changes["is_verified"] = data.is_verified
        user.is_verified = data.is_verified

    record_audit_log(
        db,
        actor=admin,
        action="admin.user_updated",
        target_type="user",
        target_id=user.user_id,
        metadata=changes,
    )
    db.commit()
    db.refresh(user)
    return to_user_out(user)


@router.get("/campaigns")
def list_campaigns_for_moderation(db: Session = Depends(get_db), _: User = Depends(admin_only)):
    """List all platform campaigns for admin moderation."""
    rows = db.scalars(select(Campaign).order_by(Campaign.created_at.desc())).all()
    return [
        {
            "campaign_id": c.campaign_id,
            "marketing_user_id": c.marketing_user_id,
            "title": c.title,
            "budget_inr": c.budget_inr,
            "status": c.status,
            "moderation_status": c.moderation_status,
            "created_at": c.created_at.isoformat() if c.created_at else None,
        }
        for c in rows
    ]


@router.patch("/campaigns/{campaign_id}/moderate")
def moderate_campaign(
    campaign_id: int,
    body: ModerationUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(admin_only),
):
    """Approve, flag, or remove a campaign."""
    camp = db.get(Campaign, campaign_id)
    if not camp:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Campaign not found")
    camp.moderation_status = body.moderation_status
    record_audit_log(
        db,
        actor=admin,
        action="admin.campaign_moderated",
        target_type="campaign",
        target_id=camp.campaign_id,
        metadata={"moderation_status": body.moderation_status},
    )
    db.commit()
    return {"campaign_id": camp.campaign_id, "moderation_status": camp.moderation_status}


@router.get("/posts")
def list_posts_for_moderation(
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(admin_only),
):
    """List recent creator posts for admin content moderation (no private OAuth tokens)."""
    rows = db.scalars(select(Post).order_by(Post.fetched_at.desc()).limit(limit)).all()
    return [
        {
            "post_id": p.post_id,
            "account_id": p.account_id,
            "content_type": p.content_type,
            "caption": p.caption,
            "moderation_status": p.moderation_status,
            "published_at": p.published_at.isoformat() if p.published_at else None,
        }
        for p in rows
    ]


@router.patch("/posts/{post_id}/moderate")
def moderate_post(
    post_id: int,
    body: ModerationUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(admin_only),
):
    """Approve, flag, or remove a post."""
    post = db.get(Post, post_id)
    if not post:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Post not found")
    post.moderation_status = body.moderation_status
    record_audit_log(
        db,
        actor=admin,
        action="admin.post_moderated",
        target_type="post",
        target_id=post.post_id,
        metadata={"moderation_status": body.moderation_status},
    )
    db.commit()
    return {"post_id": post.post_id, "moderation_status": post.moderation_status}


@router.get("/audit-logs")
def list_audit_logs(
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(admin_only),
):
    """Return latest immutable audit log entries for admin inspection."""
    rows = db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.log_id.desc()).limit(limit)).all()
    return [
        {
            "log_id": r.log_id,
            "actor_user_id": r.actor_user_id,
            "actor_role": r.actor_role,
            "action": r.action,
            "target_type": r.target_type,
            "target_id": r.target_id,
            "metadata": r.metadata_json,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.get("/health")
def get_platform_health(db: Session = Depends(get_db), _: User = Depends(admin_only)):
    """Return platform-wide sync health, AI/RAG health, failed jobs, and entity counts."""
    ai_state = get_ai_health_state()
    index_size = db.scalar(select(func.count(ContentEmbedding.embedding_id))) or 0
    latest_chunk_at = db.scalar(select(func.max(ContentEmbedding.created_at)))
    failed_jobs = db.scalars(
        select(AiIndexJob)
        .where(AiIndexJob.status == "failed")
        .order_by(AiIndexJob.created_at.desc())
        .limit(10)
    ).all()
    stale_accounts = db.scalars(
        select(SocialAccount)
        .where(SocialAccount.is_active.is_(True), SocialAccount.last_synced_at.is_(None))
        .limit(20)
    ).all()

    return {
        "counts": {
            "users": int(db.scalar(select(func.count(User.user_id))) or 0),
            "unverified_marketing": int(
                db.scalar(select(func.count(User.user_id)).where(User.role == "marketing_team", User.is_verified.is_(False))) or 0
            ),
            "campaigns": int(db.scalar(select(func.count(Campaign.campaign_id))) or 0),
            "social_accounts": int(db.scalar(select(func.count(SocialAccount.account_id))) or 0),
        },
        "ai_health": {
            **ai_state,
            "index_size": int(index_size),
            "index_freshness": latest_chunk_at.isoformat() if latest_chunk_at else None,
        },
        "failed_index_jobs": [
            {
                "job_id": j.job_id,
                "user_id": j.user_id,
                "error_message": j.error_message,
                "created_at": j.created_at.isoformat() if j.created_at else None,
            }
            for j in failed_jobs
        ],
        "unsynced_accounts_count": len(stale_accounts),
    }
