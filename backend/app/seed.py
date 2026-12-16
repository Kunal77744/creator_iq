"""Demo users and sample demo records so every role can be tried without manual setup (development only)."""
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import (
    Agency,
    AgencyCreator,
    Campaign,
    CampaignInvite,
    Creator,
    Notification,
    RevenueEntry,
    User,
)
from .roles import ADMIN, AGENCY, CREATOR, MARKETING_TEAM
from .security import hash_password

DEMO_PASSWORD = "Demo@1234"
DEMO_USERS = [
    ("Kunal Deshmukh", "creator@creatoriq.com", CREATOR),
    ("Apex Talent Agency", "agency@creatoriq.com", AGENCY),
    ("Growth Marketing", "marketing@creatoriq.com", MARKETING_TEAM),
    ("Super Admin", "admin@creatoriq.com", ADMIN),
]


def seed_demo_users(db: Session) -> None:
    """Create missing demo users, role profiles, agency-creator link, and demo campaign/revenue/alerts."""
    for name, email, role in DEMO_USERS:
        if db.scalar(select(User).where(User.email == email)):
            continue
        user = User(
            name=name,
            email=email,
            password_hash=hash_password(DEMO_PASSWORD),
            role=role,
            is_verified=True,
        )
        if role == CREATOR:
            user.creator = Creator(creator_name=name, location="India")
        elif role == AGENCY:
            user.agency = Agency(agency_name="Apex Talent Agency", location="India")
        db.add(user)
    db.commit()

    agency = db.scalar(select(Agency).join(User).where(User.email == "agency@creatoriq.com"))
    creator_user = db.scalar(select(User).where(User.email == "creator@creatoriq.com"))
    creator = db.scalar(select(Creator).where(Creator.user_id == creator_user.user_id)) if creator_user else None
    marketing_user = db.scalar(select(User).where(User.email == "marketing@creatoriq.com"))

    if agency and creator and not db.get(AgencyCreator, (agency.agency_id, creator.creator_id)):
        db.add(
            AgencyCreator(
                agency_id=agency.agency_id,
                creator_id=creator.creator_id,
                status="accepted",
                visibility_scopes=["analytics", "campaigns", "revenue"],
            )
        )
        db.commit()

    if creator_user and not db.scalar(select(RevenueEntry.revenue_id).where(RevenueEntry.user_id == creator_user.user_id)):
        today = date.today()
        samples = [
            ("sponsorship", "Notion AI Campus Campaign", "YouTube", 24000.0, "paid", today - timedelta(days=3)),
            ("ad_revenue", "YouTube AdSense Monthly Payout", "YouTube", 14500.0, "paid", today - timedelta(days=8)),
            ("brand_collab", "Boat Audio Reel Integration", "Instagram", 18000.0, "paid", today - timedelta(days=14)),
            ("affiliate", "Amazon Tech Gear Links", "YouTube", 6200.0, "paid", today - timedelta(days=19)),
            ("subscription", "Channel Memberships", "YouTube", 4800.0, "paid", today - timedelta(days=25)),
            ("sponsorship", "Scaler Dev Workshop Promo", "LinkedIn", 15000.0, "pending", today - timedelta(days=1)),
        ]
        for src, title, plat, amt, st, dt in samples:
            db.add(
                RevenueEntry(
                    user_id=creator_user.user_id,
                    source=src,
                    title=title,
                    platform=plat,
                    amount=amt,
                    status=st,
                    earned_at=dt,
                )
            )
        db.commit()

    if creator_user and not db.scalar(select(Notification.notification_id).where(Notification.user_id == creator_user.user_id)):
        notif_samples = [
            ("Engagement Spike Detected", "Your latest YouTube video crossed 7.5% engagement rate, 18% above your 30-day average.", "engagement"),
            ("Sponsorship Payout Received", "Notion AI Campus Campaign (₹24,000) has been marked as paid.", "revenue"),
            ("Weekly Analytics Report Ready", "Your weekly multi-platform performance summary is ready to export in Reports.", "performance"),
            ("New Campaign Invite", "Growth Marketing invited you to 'CreatorIQ Q4 Demo Launch' (₹25,000).", "campaign"),
        ]
        for title, msg, cat in notif_samples:
            db.add(Notification(user_id=creator_user.user_id, title=title, message=msg, category=cat, is_read=False))
        db.commit()

    if marketing_user and creator and not db.scalar(select(Campaign.campaign_id).where(Campaign.marketing_user_id == marketing_user.user_id)):
        camp = Campaign(
            marketing_user_id=marketing_user.user_id,
            title="CreatorIQ Q4 Demo Launch",
            brief="Showcase CreatorIQ analytics & AI Copilot in a dedicated YouTube integration.",
            budget_inr=50000.0,
            platforms=["YouTube"],
            deliverables="1 dedicated YouTube video + pinned link",
            status="active",
        )
        db.add(camp)
        db.flush()
        db.add(
            CampaignInvite(
                campaign_id=camp.campaign_id,
                creator_id=creator.creator_id,
                agency_id=agency.agency_id if agency else None,
                invited_by_user_id=marketing_user.user_id,
                agreed_rate_inr=25000.0,
                status="pending",
                note="Demo campaign invite ready for acceptance on /invitations",
            )
        )
        db.commit()
