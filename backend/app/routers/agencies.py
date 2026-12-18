"""Agency profile endpoints, consent-based creator roster requests, and real aggregated overview KPIs."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user, require_roles
from ..models import (
    Agency,
    AgencyCreator,
    AudienceAnalytics,
    Campaign,
    CampaignInvite,
    CampaignPayout,
    Creator,
    Notification,
    RevenueEntry,
    User,
)
from ..roles import ADMIN, AGENCY
from ..schemas import AgencyCreatorAdd, AgencyOut, AgencyUpdate, CreatorOut
from ..services.audit import record_audit_log

router = APIRouter(prefix="/agencies", tags=["Agencies"])


def _own_agency(user: User, db: Session) -> Agency:
    """Return the logged-in user's Agency profile, creating one if missing."""
    agency = db.scalar(select(Agency).where(Agency.user_id == user.user_id))
    if agency is None:
        agency = Agency(user_id=user.user_id)
        db.add(agency)
        db.commit()
        db.refresh(agency)
    return agency


def _get_or_404(agency_id: int, db: Session) -> Agency:
    """Fetch an Agency by ID or raise 404."""
    agency = db.get(Agency, agency_id)
    if agency is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Agency not found")
    return agency


def _apply(agency: Agency, data: AgencyUpdate, db: Session) -> Agency:
    """Apply partial updates from AgencyUpdate to the Agency model and commit."""
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(agency, field, value)
    db.commit()
    db.refresh(agency)
    return agency


@router.get("/me", response_model=AgencyOut)
def get_my_agency(user: User = Depends(require_roles(AGENCY)), db: Session = Depends(get_db)):
    """Return the current agency user's profile."""
    return _own_agency(user, db)


@router.put("/me", response_model=AgencyOut)
def update_my_agency(
    data: AgencyUpdate, user: User = Depends(require_roles(AGENCY)), db: Session = Depends(get_db)
):
    """Update the current agency user's profile fields."""
    return _apply(_own_agency(user, db), data, db)


def _compute_creator_growth(db: Session, account_ids: list[int]) -> str | None:
    """Compute follower growth percentage from stored AudienceAnalytics snapshots if >= 2 days exist."""
    if not account_ids:
        return None
    snaps = db.scalars(
        select(AudienceAnalytics)
        .where(AudienceAnalytics.account_id.in_(account_ids), AudienceAnalytics.followers.is_not(None))
        .order_by(AudienceAnalytics.date.asc())
    ).all()
    if len(snaps) < 2:
        return None
    first = snaps[0].followers or 0
    last = snaps[-1].followers or 0
    if first <= 0:
        return None
    pct = round(((last - first) / first) * 100, 1)
    return f"+{pct}%" if pct >= 0 else f"{pct}%"


@router.get("/me/overview")
def get_agency_overview(user: User = Depends(require_roles(AGENCY)), db: Session = Depends(get_db)):
    """Aggregate real KPIs, accepted creator summaries, campaigns, and revenue for the agency dashboard."""
    agency = _own_agency(user, db)
    accepted_links = db.scalars(
        select(AgencyCreator).where(
            AgencyCreator.agency_id == agency.agency_id,
            AgencyCreator.status == "accepted",
        )
    ).all()
    link_map = {link.creator_id: link for link in accepted_links}
    creators = (
        db.scalars(
            select(Creator).where(Creator.creator_id.in_(list(link_map.keys()))).order_by(Creator.creator_id)
        ).all()
        if link_map
        else []
    )

    if not creators:
        return {
            "has_creators": False,
            "total_creators": 0,
            "total_followers": 0,
            "total_views": 0,
            "kpis": [
                {"label": "Total Creators", "value": "0", "delta": None, "sub": "No accepted creators yet", "icon": "audience", "tone": "violet"},
                {"label": "Total Followers", "value": "0", "delta": None, "sub": "Across accepted accounts", "icon": "users", "tone": "indigo"},
                {"label": "Total Views", "value": "0", "delta": None, "sub": "Across accepted accounts", "icon": "eye", "tone": "blue"},
                {"label": "Active Campaigns", "value": "0", "delta": None, "sub": "0 active invites", "icon": "campaign", "tone": "rose"},
                {"label": "Total Revenue", "value": "₹0", "delta": None, "sub": "From accepted creators", "icon": "wallet", "tone": "amber"},
            ],
            "creators": [],
            "platform_dist": [],
            "performance": [],
        }

    total_followers = 0
    total_views = 0
    platform_counts: dict[str, int] = {}
    creators_list = []
    campaign_creator_ids: list[int] = []
    revenue_user_ids: list[int] = []

    for c in creators:
        scopes = link_map[c.creator_id].visibility_scopes or ["analytics", "campaigns", "revenue"]
        if "campaigns" in scopes:
            campaign_creator_ids.append(c.creator_id)
        if "revenue" in scopes:
            revenue_user_ids.append(c.user_id)

        active_accounts = [a for a in c.social_accounts if a.is_active]
        c_followers = sum(a.followers for a in active_accounts)
        c_views = sum(a.total_views for a in active_accounts)
        total_followers += c_followers
        total_views += c_views

        main_plat = active_accounts[0].platform.capitalize() if active_accounts else "YouTube"
        for a in active_accounts:
            p = (a.platform or "other").capitalize()
            platform_counts[p] = platform_counts.get(p, 0) + a.followers

        rates = [
            p.analytics.engagement_rate
            for a in active_accounts
            for p in a.posts
            if p.analytics and p.analytics.engagement_rate is not None
        ]
        avg_eng = f"{round(sum(rates) / len(rates), 2)}%" if rates else None
        growth = _compute_creator_growth(db, [a.account_id for a in active_accounts])
        creators_list.append({
            "creator_id": c.creator_id,
            "name": c.creator_name or (c.user.name if c.user else f"Creator #{c.creator_id}"),
            "platform": main_plat,
            "followers": f"{c_followers:,}" if c_followers < 1_000_000 else f"{round(c_followers / 1_000_000, 1)}M",
            "views": f"{c_views:,}" if c_views < 1_000_000 else f"{round(c_views / 1_000_000, 1)}M",
            "eng": avg_eng or "0%",
            "growth": growth or "0%",
        })

    # Compute real active campaigns & earnings for accepted creators
    active_campaign_ids: set[int] = set()
    performance_rows: list[dict] = []
    if campaign_creator_ids:
        invites = db.scalars(
            select(CampaignInvite).where(
                CampaignInvite.creator_id.in_(campaign_creator_ids),
                CampaignInvite.status.in_(["accepted", "completed"]),
            )
        ).all()
        for inv in invites:
            camp = db.get(Campaign, inv.campaign_id)
            if camp and camp.status == "active" and camp.moderation_status != "removed":
                active_campaign_ids.add(camp.campaign_id)
        for cid in list(active_campaign_ids)[:5]:
            camp = db.get(Campaign, cid)
            if camp:
                payouts = db.scalars(
                    select(CampaignPayout).where(
                        CampaignPayout.campaign_id == cid,
                        CampaignPayout.creator_id.in_(campaign_creator_ids),
                    )
                ).all()
                performance_rows.append({
                    "campaign_id": camp.campaign_id,
                    "title": camp.title,
                    "status": camp.status,
                    "payouts_inr": round(sum(p.amount_inr for p in payouts), 2),
                })

    total_revenue_inr = 0.0
    if revenue_user_ids:
        revs = db.scalars(select(RevenueEntry).where(RevenueEntry.user_id.in_(revenue_user_ids))).all()
        total_revenue_inr = round(sum(r.amount for r in revs if r.status == "paid"), 2)

    tot_plat_followers = sum(platform_counts.values()) or 1
    platform_colors = {"Youtube": "#ef4444", "Instagram": "#d946a8", "Linkedin": "#2563eb"}
    platform_dist = [
        {"name": p, "value": round((cnt / tot_plat_followers) * 100), "color": platform_colors.get(p, "#6d4ae8")}
        for p, cnt in platform_counts.items()
    ]

    kpis = [
        {"label": "Total Creators", "value": str(len(creators)), "delta": None, "sub": "accepted creators", "icon": "audience", "tone": "violet"},
        {"label": "Total Followers", "value": f"{total_followers:,}" if total_followers < 1_000_000 else f"{round(total_followers / 1_000_000, 1)}M", "delta": None, "sub": "across all platforms", "icon": "users", "tone": "indigo"},
        {"label": "Total Views", "value": f"{total_views:,}" if total_views < 1_000_000 else f"{round(total_views / 1_000_000, 1)}M", "delta": None, "sub": "across all videos", "icon": "eye", "tone": "blue"},
        {"label": "Active Campaigns", "value": str(len(active_campaign_ids)), "delta": None, "sub": f"{len(active_campaign_ids)} live collaborations", "icon": "campaign", "tone": "rose"},
        {"label": "Total Revenue", "value": f"₹{total_revenue_inr:,.0f}", "delta": None, "sub": "settled creator payouts", "icon": "wallet", "tone": "amber"},
    ]

    return {
        "has_creators": True,
        "total_creators": len(creators),
        "total_followers": total_followers,
        "total_views": total_views,
        "active_campaigns": len(active_campaign_ids),
        "total_revenue_inr": total_revenue_inr,
        "kpis": kpis,
        "creators": creators_list,
        "platform_dist": platform_dist,
        "performance": performance_rows,
    }


@router.get("/me/creators", response_model=list[CreatorOut])
def list_my_creators(user: User = Depends(require_roles(AGENCY)), db: Session = Depends(get_db)):
    """List only creators who have accepted this agency's link request."""
    agency = _own_agency(user, db)
    stmt = (
        select(Creator)
        .join(AgencyCreator, AgencyCreator.creator_id == Creator.creator_id)
        .where(AgencyCreator.agency_id == agency.agency_id, AgencyCreator.status == "accepted")
        .order_by(Creator.creator_id)
    )
    return db.scalars(stmt).all()


@router.get("/me/creator-requests")
def list_creator_requests(user: User = Depends(require_roles(AGENCY)), db: Session = Depends(get_db)):
    """List all creator link requests (requested, accepted, revoked) sent by this agency."""
    agency = _own_agency(user, db)
    links = db.scalars(select(AgencyCreator).where(AgencyCreator.agency_id == agency.agency_id)).all()
    out = []
    for link in links:
        creator = db.get(Creator, link.creator_id)
        out.append({
            "creator_id": link.creator_id,
            "creator_name": creator.creator_name if creator else f"Creator #{link.creator_id}",
            "status": link.status,
            "visibility_scopes": link.visibility_scopes or ["analytics", "campaigns", "revenue"],
            "requested_at": link.requested_at.isoformat() if link.requested_at else None,
            "responded_at": link.responded_at.isoformat() if link.responded_at else None,
        })
    return out


@router.post("/me/creators", status_code=status.HTTP_201_CREATED)
def request_creator_link(
    data: AgencyCreatorAdd, user: User = Depends(require_roles(AGENCY)), db: Session = Depends(get_db)
):
    """Send a consent-based link request to a creator (creator must accept before access is granted)."""
    agency = _own_agency(user, db)
    creator = db.get(Creator, data.creator_id)
    if creator is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Creator not found")

    existing = db.get(AgencyCreator, (agency.agency_id, creator.creator_id))
    if existing:
        if existing.status == "accepted":
            raise HTTPException(status.HTTP_409_CONFLICT, detail="This creator is already linked to your agency")
        if existing.status == "requested":
            raise HTTPException(status.HTTP_409_CONFLICT, detail="A link request is already pending for this creator")
        existing.status = "requested"
        existing.requested_at = datetime.now(timezone.utc)
        existing.responded_at = None
        link = existing
    else:
        link = AgencyCreator(
            agency_id=agency.agency_id,
            creator_id=creator.creator_id,
            status="requested",
            visibility_scopes=["analytics", "campaigns", "revenue"],
        )
        db.add(link)

    db.add(
        Notification(
            user_id=creator.user_id,
            title="New agency link request",
            message=f"{agency.agency_name or user.name} requested to link your CreatorIQ profile.",
            category="agency",
        )
    )
    record_audit_log(
        db,
        actor=user,
        action="agency_link.requested",
        target_type="agency_creator",
        target_id=f"{agency.agency_id}:{creator.creator_id}",
    )
    db.commit()
    return {
        "agency_id": agency.agency_id,
        "creator_id": creator.creator_id,
        "status": link.status,
        "visibility_scopes": link.visibility_scopes,
    }


@router.delete("/me/creators/{creator_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_creator(
    creator_id: int, user: User = Depends(require_roles(AGENCY)), db: Session = Depends(get_db)
):
    """Remove/cancel an agency-creator link or request."""
    agency = _own_agency(user, db)
    link = db.get(AgencyCreator, (agency.agency_id, creator_id))
    if link is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="This creator is not linked to your agency")
    db.delete(link)
    record_audit_log(
        db,
        actor=user,
        action="agency_link.removed",
        target_type="agency_creator",
        target_id=f"{agency.agency_id}:{creator_id}",
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- by id (declared after /me routes so "me" is not read as an id) ----
@router.get("/{agency_id}", response_model=AgencyOut)
def get_agency(agency_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Return an agency profile by ID (allowed for owner or admin)."""
    agency = _get_or_404(agency_id, db)
    if user.user_id != agency.user_id and user.role != ADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="You cannot access another agency's profile")
    return agency


@router.put("/{agency_id}", response_model=AgencyOut)
def update_agency(
    agency_id: int, data: AgencyUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Update an agency profile by ID (allowed for owner or admin)."""
    agency = _get_or_404(agency_id, db)
    if user.user_id != agency.user_id and user.role != ADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="You can only edit your own agency profile")
    return _apply(agency, data, db)
