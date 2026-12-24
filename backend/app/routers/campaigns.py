"""Connected Campaign workflow: creation, invites, post linking, performance, and payouts -> RevenueEntry."""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user, require_roles
from ..models import (
    AgencyCreator,
    Campaign,
    CampaignInvite,
    CampaignPayout,
    CampaignPost,
    Creator,
    Notification,
    Post,
    PostAnalytics,
    RevenueEntry,
    SocialAccount,
    User,
)
from ..roles import ADMIN, AGENCY, CREATOR, MARKETING_TEAM
from ..services.audit import record_audit_log

router = APIRouter(prefix="/campaigns", tags=["Campaigns"])


class CampaignCreate(BaseModel):
    title: str = Field(min_length=2, max_length=150)
    brief: str = Field(min_length=5, max_length=4000)
    budget_inr: Decimal = Field(ge=0, le=100_000_000)
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    platforms: list[str] = Field(default_factory=lambda: ["YouTube"])
    deliverables: Optional[str] = Field(default=None, max_length=2000)
    status: Literal["draft", "active", "paused", "completed", "cancelled"] = "active"


class CampaignUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=2, max_length=150)
    brief: Optional[str] = Field(default=None, min_length=5, max_length=4000)
    budget_inr: Optional[Decimal] = Field(default=None, ge=0, le=100_000_000)
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    platforms: Optional[list[str]] = None
    deliverables: Optional[str] = Field(default=None, max_length=2000)
    status: Optional[Literal["draft", "active", "paused", "completed", "cancelled"]] = None


class InviteCreate(BaseModel):
    creator_id: int
    agency_id: Optional[int] = None
    agreed_rate_inr: Decimal = Field(default=Decimal("0.00"), ge=0, le=50_000_000)
    note: Optional[str] = Field(default=None, max_length=1000)


class InviteRespond(BaseModel):
    action: Literal["accept", "decline", "complete"]


class CampaignPostLink(BaseModel):
    post_id: int


class PayoutCreate(BaseModel):
    creator_id: int
    amount_inr: Decimal = Field(gt=0, le=50_000_000)


def _accepted_agency_creator_ids(db: Session, agency_id: int, scope: str = "campaigns") -> list[int]:
    links = db.scalars(
        select(AgencyCreator).where(
            AgencyCreator.agency_id == agency_id,
            AgencyCreator.status == "accepted",
        )
    ).all()
    out: list[int] = []
    for link in links:
        scopes = link.visibility_scopes or ["analytics", "campaigns", "revenue"]
        if scope in scopes:
            out.append(link.creator_id)
    return out


def _serialize_campaign(db: Session, c: Campaign) -> dict:
    invites = db.scalars(select(CampaignInvite).where(CampaignInvite.campaign_id == c.campaign_id)).all()
    linked_posts = db.scalars(select(CampaignPost).where(CampaignPost.campaign_id == c.campaign_id)).all()
    payouts = db.scalars(select(CampaignPayout).where(CampaignPayout.campaign_id == c.campaign_id)).all()

    post_ids = [lp.post_id for lp in linked_posts]
    total_views = 0
    total_likes = 0
    total_comments = 0
    total_shares = 0
    eng_rates: list[float] = []
    posts_detail: list[dict] = []
    if post_ids:
        rows = db.execute(
            select(Post, PostAnalytics)
            .outerjoin(PostAnalytics, PostAnalytics.post_id == Post.post_id)
            .where(Post.post_id.in_(post_ids))
        ).all()
        for post, pa in rows:
            views = pa.views if pa else 0
            likes = pa.likes if pa else 0
            comments = pa.comments if pa else 0
            shares = pa.shares if pa else 0
            eng = pa.engagement_rate if (pa and pa.engagement_rate is not None) else 0.0
            total_views += views
            total_likes += likes
            total_comments += comments
            total_shares += shares
            if pa and pa.engagement_rate is not None:
                eng_rates.append(pa.engagement_rate)
            posts_detail.append({
                "post_id": post.post_id,
                "caption": post.caption,
                "content_type": post.content_type,
                "views": views,
                "likes": likes,
                "comments": comments,
                "engagement_rate": eng,
            })

    avg_eng = round(sum(eng_rates) / len(eng_rates), 2) if eng_rates else 0.0
    total_paid_inr = round(sum(p.amount_inr for p in payouts if p.status == "paid"), 2)
    total_pending_inr = round(sum(p.amount_inr for p in payouts if p.status != "paid"), 2)

    return {
        "campaign_id": c.campaign_id,
        "marketing_user_id": c.marketing_user_id,
        "title": c.title,
        "brief": c.brief,
        "budget_inr": c.budget_inr,
        "start_date": c.start_date.isoformat() if c.start_date else None,
        "end_date": c.end_date.isoformat() if c.end_date else None,
        "platforms": c.platforms or [],
        "deliverables": c.deliverables,
        "status": c.status,
        "moderation_status": c.moderation_status,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "invites_count": len(invites),
        "accepted_count": sum(1 for i in invites if i.status in ("accepted", "completed")),
        "performance": {
            "linked_posts": len(posts_detail),
            "total_views": total_views,
            "total_likes": total_likes,
            "total_comments": total_comments,
            "total_shares": total_shares,
            "avg_engagement_rate": avg_eng,
            "posts": posts_detail,
        },
        "payouts_summary": {
            "total_paid_inr": total_paid_inr,
            "total_pending_inr": total_pending_inr,
            "count": len(payouts),
        },
    }


def _can_view_campaign(db: Session, user: User, campaign: Campaign) -> bool:
    if user.role == ADMIN:
        return True
    if user.role == MARKETING_TEAM and campaign.marketing_user_id == user.user_id:
        return True
    if user.role == CREATOR and user.creator:
        inv = db.scalar(
            select(CampaignInvite).where(
                CampaignInvite.campaign_id == campaign.campaign_id,
                CampaignInvite.creator_id == user.creator.creator_id,
            )
        )
        return inv is not None
    if user.role == AGENCY and user.agency:
        cids = _accepted_agency_creator_ids(db, user.agency.agency_id, scope="campaigns")
        if not cids:
            return False
        inv = db.scalar(
            select(CampaignInvite).where(
                CampaignInvite.campaign_id == campaign.campaign_id,
                CampaignInvite.creator_id.in_(cids),
            )
        )
        return inv is not None
    return False


@router.post("", status_code=status.HTTP_201_CREATED)
def create_campaign(
    body: CampaignCreate,
    current_user: User = Depends(require_roles(MARKETING_TEAM)),
    db: Session = Depends(get_db),
):
    """Create a new brand campaign owned by the authenticated marketing_team user."""
    campaign = Campaign(
        marketing_user_id=current_user.user_id,
        title=body.title.strip(),
        brief=body.brief.strip(),
        budget_inr=body.budget_inr,
        start_date=body.start_date,
        end_date=body.end_date,
        platforms=body.platforms,
        deliverables=body.deliverables,
        status=body.status,
    )
    db.add(campaign)
    db.flush()
    record_audit_log(
        db,
        actor=current_user,
        action="campaign.created",
        target_type="campaign",
        target_id=campaign.campaign_id,
        metadata={"title": campaign.title, "budget_inr": float(campaign.budget_inr)},
    )
    db.commit()
    db.refresh(campaign)
    return _serialize_campaign(db, campaign)


@router.get("")
def list_campaigns(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """List campaigns visible to the current user's role."""
    if current_user.role == ADMIN:
        rows = db.scalars(select(Campaign).order_by(Campaign.created_at.desc())).all()
    elif current_user.role == MARKETING_TEAM:
        rows = db.scalars(
            select(Campaign)
            .where(Campaign.marketing_user_id == current_user.user_id)
            .order_by(Campaign.created_at.desc())
        ).all()
    elif current_user.role == CREATOR and current_user.creator:
        inv_cids = list(
            db.scalars(
                select(CampaignInvite.campaign_id).where(CampaignInvite.creator_id == current_user.creator.creator_id)
            ).all()
        )
        rows = (
            db.scalars(
                select(Campaign)
                .where(Campaign.campaign_id.in_(inv_cids), Campaign.moderation_status != "removed")
                .order_by(Campaign.created_at.desc())
            ).all()
            if inv_cids
            else []
        )
    elif current_user.role == AGENCY and current_user.agency:
        cids = _accepted_agency_creator_ids(db, current_user.agency.agency_id, scope="campaigns")
        if not cids:
            rows = []
        else:
            inv_cids = list(
                db.scalars(
                    select(CampaignInvite.campaign_id).where(CampaignInvite.creator_id.in_(cids))
                ).all()
            )
            rows = (
                db.scalars(
                    select(Campaign)
                    .where(Campaign.campaign_id.in_(inv_cids), Campaign.moderation_status != "removed")
                    .order_by(Campaign.created_at.desc())
                ).all()
                if inv_cids
                else []
            )
    else:
        rows = []
    return [_serialize_campaign(db, c) for c in rows]


@router.get("/invites/me")
def list_my_invites(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """List campaign invitations for the current creator or accepted agency creators."""
    if current_user.role == CREATOR and current_user.creator:
        invites = db.scalars(
            select(CampaignInvite)
            .where(CampaignInvite.creator_id == current_user.creator.creator_id)
            .order_by(CampaignInvite.created_at.desc())
        ).all()
    elif current_user.role == AGENCY and current_user.agency:
        cids = _accepted_agency_creator_ids(db, current_user.agency.agency_id, scope="campaigns")
        invites = (
            db.scalars(
                select(CampaignInvite)
                .where(CampaignInvite.creator_id.in_(cids))
                .order_by(CampaignInvite.created_at.desc())
            ).all()
            if cids
            else []
        )
    else:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Only creators or agencies can view creator invites")

    out = []
    for inv in invites:
        camp = db.get(Campaign, inv.campaign_id)
        creator = db.get(Creator, inv.creator_id)
        out.append({
            "invite_id": inv.invite_id,
            "campaign_id": inv.campaign_id,
            "campaign_title": camp.title if camp else "Campaign",
            "campaign_brief": camp.brief if camp else "",
            "campaign_status": camp.status if camp else "unknown",
            "creator_id": inv.creator_id,
            "creator_name": creator.creator_name if creator else f"Creator #{inv.creator_id}",
            "agency_id": inv.agency_id,
            "agreed_rate_inr": inv.agreed_rate_inr,
            "status": inv.status,
            "note": inv.note,
            "created_at": inv.created_at.isoformat() if inv.created_at else None,
            "responded_at": inv.responded_at.isoformat() if inv.responded_at else None,
        })
    return out


@router.post("/invites/{invite_id}/respond")
def respond_to_invite(
    invite_id: int,
    body: InviteRespond,
    current_user: User = Depends(require_roles(CREATOR)),
    db: Session = Depends(get_db),
):
    """Creator accepts, declines, or marks completed a campaign invitation."""
    inv = db.get(CampaignInvite, invite_id)
    if not inv or not current_user.creator or inv.creator_id != current_user.creator.creator_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Campaign invite not found")

    status_map = {"accept": "accepted", "decline": "declined", "complete": "completed"}
    allowed_transitions = {
        "pending": {"accepted", "declined"},
        "accepted": {"completed", "cancelled"},
        "declined": set(),
        "completed": set(),
        "cancelled": set(),
    }
    next_status = status_map[body.action]
    if next_status not in allowed_transitions.get(inv.status, set()):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot transition invite from '{inv.status}' to '{next_status}'.",
        )
    inv.status = next_status
    inv.responded_at = datetime.now(timezone.utc)

    camp = db.get(Campaign, inv.campaign_id)
    if camp:
        db.add(
            Notification(
                user_id=camp.marketing_user_id,
                title=f"Campaign invite {inv.status}",
                message=f"{current_user.name} {inv.status} your invite for '{camp.title}'.",
                category="campaign",
            )
        )
    record_audit_log(
        db,
        actor=current_user,
        action=f"campaign_invite.{inv.status}",
        target_type="campaign_invite",
        target_id=inv.invite_id,
        metadata={"campaign_id": inv.campaign_id},
    )
    db.commit()
    return {"invite_id": inv.invite_id, "status": inv.status, "responded_at": inv.responded_at.isoformat()}


@router.get("/{campaign_id}")
def get_campaign_detail(
    campaign_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return campaign details, invites, linked post performance, and payouts (strictly authorized)."""
    campaign = db.get(Campaign, campaign_id)
    if not campaign or not _can_view_campaign(db, current_user, campaign):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Campaign not found")

    data = _serialize_campaign(db, campaign)
    invites = db.scalars(select(CampaignInvite).where(CampaignInvite.campaign_id == campaign_id)).all()
    payouts = db.scalars(select(CampaignPayout).where(CampaignPayout.campaign_id == campaign_id)).all()

    data["invites"] = [
        {
            "invite_id": i.invite_id,
            "creator_id": i.creator_id,
            "agency_id": i.agency_id,
            "agreed_rate_inr": i.agreed_rate_inr,
            "status": i.status,
            "note": i.note,
        }
        for i in invites
    ]
    data["payouts"] = [
        {
            "payout_id": p.payout_id,
            "creator_id": p.creator_id,
            "amount_inr": p.amount_inr,
            "status": p.status,
            "revenue_entry_id": p.revenue_entry_id,
            "paid_at": p.paid_at.isoformat() if p.paid_at else None,
        }
        for p in payouts
    ]
    return data


@router.patch("/{campaign_id}")
def update_campaign(
    campaign_id: int,
    body: CampaignUpdate,
    current_user: User = Depends(require_roles(MARKETING_TEAM)),
    db: Session = Depends(get_db),
):
    """Update a campaign owned by the current marketing_team user."""
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.marketing_user_id != current_user.user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Campaign not found")

    for field, val in body.model_dump(exclude_unset=True).items():
        setattr(campaign, field, val)
    record_audit_log(
        db,
        actor=current_user,
        action="campaign.updated",
        target_type="campaign",
        target_id=campaign.campaign_id,
    )
    db.commit()
    db.refresh(campaign)
    return _serialize_campaign(db, campaign)


@router.post("/{campaign_id}/invites", status_code=status.HTTP_201_CREATED)
def invite_creator(
    campaign_id: int,
    body: InviteCreate,
    current_user: User = Depends(require_roles(MARKETING_TEAM)),
    db: Session = Depends(get_db),
):
    """Invite a creator (directly or via an accepted agency) to a campaign. Requires verified marketing account."""
    if not getattr(current_user, "is_verified", False):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail="Your marketing account is pending admin verification before sending invites.",
        )

    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.marketing_user_id != current_user.user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Campaign not found")

    creator = db.get(Creator, body.creator_id)
    if not creator:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Creator not found")

    if body.agency_id is not None:
        link = db.get(AgencyCreator, (body.agency_id, creator.creator_id))
        if not link or link.status != "accepted":
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                detail="Creator does not have an accepted link with the specified agency.",
            )

    existing = db.scalar(
        select(CampaignInvite).where(
            CampaignInvite.campaign_id == campaign_id,
            CampaignInvite.creator_id == creator.creator_id,
        )
    )
    if existing:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Creator is already invited to this campaign")

    invite = CampaignInvite(
        campaign_id=campaign_id,
        creator_id=creator.creator_id,
        agency_id=body.agency_id,
        invited_by_user_id=current_user.user_id,
        agreed_rate_inr=body.agreed_rate_inr,
        note=body.note,
    )
    db.add(invite)
    db.add(
        Notification(
            user_id=creator.user_id,
            title=f"New campaign invite: {campaign.title}",
            message=f"{current_user.name} invited you to '{campaign.title}' (rate ₹{body.agreed_rate_inr:,.0f}).",
            category="campaign",
        )
    )
    db.flush()
    record_audit_log(
        db,
        actor=current_user,
        action="campaign_invite.sent",
        target_type="campaign_invite",
        target_id=invite.invite_id,
        metadata={"campaign_id": campaign_id, "creator_id": creator.creator_id, "agency_id": body.agency_id},
    )
    db.commit()
    db.refresh(invite)
    return {
        "invite_id": invite.invite_id,
        "campaign_id": invite.campaign_id,
        "creator_id": invite.creator_id,
        "agency_id": invite.agency_id,
        "agreed_rate_inr": invite.agreed_rate_inr,
        "status": invite.status,
    }


@router.post("/{campaign_id}/posts", status_code=status.HTTP_201_CREATED)
def link_post_to_campaign(
    campaign_id: int,
    body: CampaignPostLink,
    current_user: User = Depends(require_roles(CREATOR)),
    db: Session = Depends(get_db),
):
    """Link one of the creator's published posts to an accepted campaign."""
    if not current_user.creator:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Creator profile not found")

    invite = db.scalar(
        select(CampaignInvite).where(
            CampaignInvite.campaign_id == campaign_id,
            CampaignInvite.creator_id == current_user.creator.creator_id,
            CampaignInvite.status.in_(["accepted", "completed"]),
        )
    )
    if not invite:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="You must accept the campaign invite before linking posts")

    acc_ids = list(
        db.scalars(
            select(SocialAccount.account_id).where(SocialAccount.creator_id == current_user.creator.creator_id)
        ).all()
    )
    post = db.scalar(select(Post).where(Post.post_id == body.post_id, Post.account_id.in_(acc_ids))) if acc_ids else None
    if not post:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Post not found")

    existing = db.scalar(
        select(CampaignPost).where(CampaignPost.campaign_id == campaign_id, CampaignPost.post_id == post.post_id)
    )
    if existing:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Post is already linked to this campaign")

    cp = CampaignPost(campaign_id=campaign_id, post_id=post.post_id, creator_id=current_user.creator.creator_id)
    db.add(cp)
    record_audit_log(
        db,
        actor=current_user,
        action="campaign_post.linked",
        target_type="campaign",
        target_id=campaign_id,
        metadata={"post_id": post.post_id},
    )
    db.commit()
    return {"campaign_id": campaign_id, "post_id": post.post_id, "status": "linked"}


@router.post("/{campaign_id}/payouts", status_code=status.HTTP_201_CREATED)
def create_payout(
    campaign_id: int,
    body: PayoutCreate,
    current_user: User = Depends(require_roles(MARKETING_TEAM)),
    db: Session = Depends(get_db),
):
    """Create a pending payout for a creator participating in the campaign."""
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.marketing_user_id != current_user.user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Campaign not found")

    invite = db.scalar(
        select(CampaignInvite).where(
            CampaignInvite.campaign_id == campaign_id,
            CampaignInvite.creator_id == body.creator_id,
            CampaignInvite.status.in_(["accepted", "completed"]),
        )
    )
    if not invite:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Creator has not accepted this campaign")

    payout = CampaignPayout(campaign_id=campaign_id, creator_id=body.creator_id, amount_inr=body.amount_inr, status="pending")
    db.add(payout)
    db.flush()
    record_audit_log(
        db,
        actor=current_user,
        action="campaign_payout.created",
        target_type="campaign_payout",
        target_id=payout.payout_id,
        metadata={"campaign_id": campaign_id, "creator_id": body.creator_id, "amount_inr": float(body.amount_inr)},
    )
    db.commit()
    db.refresh(payout)
    return {
        "payout_id": payout.payout_id,
        "campaign_id": payout.campaign_id,
        "creator_id": payout.creator_id,
        "amount_inr": payout.amount_inr,
        "status": payout.status,
    }


@router.post("/{campaign_id}/payouts/{payout_id}/mark-paid")
def mark_payout_paid(
    campaign_id: int,
    payout_id: int,
    current_user: User = Depends(require_roles(MARKETING_TEAM)),
    db: Session = Depends(get_db),
):
    """Mark a campaign payout as paid and automatically create a RevenueEntry for the creator."""
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.marketing_user_id != current_user.user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Campaign not found")

    payout = db.scalar(
        select(CampaignPayout)
        .where(CampaignPayout.payout_id == payout_id, CampaignPayout.campaign_id == campaign_id)
        .with_for_update()
    )
    if not payout:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Payout not found")
    if payout.status == "paid":
        return {"payout_id": payout.payout_id, "status": "paid", "revenue_entry_id": payout.revenue_entry_id}

    creator = db.get(Creator, payout.creator_id)
    if not creator:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Creator not found")

    now = datetime.now(timezone.utc)
    rev = RevenueEntry(
        user_id=creator.user_id,
        source="brand_collab",
        title=f"Campaign: {campaign.title}"[:150],
        platform=(campaign.platforms[0] if campaign.platforms else "YouTube"),
        amount=payout.amount_inr,
        status="paid",
        earned_at=now.date(),
    )
    db.add(rev)
    db.flush()

    payout.status = "paid"
    payout.paid_at = now
    payout.revenue_entry_id = rev.revenue_id

    db.add(
        Notification(
            user_id=creator.user_id,
            title="Campaign payout received",
            message=f"₹{payout.amount_inr:,.0f} paid for '{campaign.title}' and added to your Revenue ledger.",
            category="revenue",
        )
    )
    record_audit_log(
        db,
        actor=current_user,
        action="campaign_payout.paid",
        target_type="campaign_payout",
        target_id=payout.payout_id,
        metadata={"campaign_id": campaign_id, "creator_id": creator.creator_id, "revenue_entry_id": rev.revenue_id},
    )
    db.commit()
    return {
        "payout_id": payout.payout_id,
        "status": "paid",
        "revenue_entry_id": rev.revenue_id,
        "paid_at": payout.paid_at.isoformat(),
    }
