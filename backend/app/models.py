"""SQLAlchemy ORM models for CreatorIQ (users, analytics, campaigns, AI/RAG, and audit logs).

users 1--1 creators      users 1--1 agencies      agencies M--N creators (agency_creators)
"""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    false,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from pgvector.sqlalchemy import Vector

from .database import Base


class User(Base):
    """Core user account storing authentication credentials and platform role."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('creator', 'agency', 'marketing_team', 'admin')", name="ck_users_role"),
    )

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(50), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # One-to-one optional profile relationships
    creator: Mapped["Creator | None"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    agency: Mapped["Agency | None"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )


class Creator(Base):
    """Creator profile linked one-to-one with a User account."""

    __tablename__ = "creators"

    creator_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.user_id", ondelete="CASCADE"), unique=True, nullable=False
    )
    creator_name: Mapped[str | None] = mapped_column(String(100))
    bio: Mapped[str | None] = mapped_column(Text)
    profile_image: Mapped[str | None] = mapped_column(String(255))
    website: Mapped[str | None] = mapped_column(String(255))
    location: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    user: Mapped[User] = relationship(back_populates="creator")
    social_accounts: Mapped[list["SocialAccount"]] = relationship(
        back_populates="creator", cascade="all, delete-orphan"
    )


class Agency(Base):
    """Talent agency profile linked one-to-one with a User account."""

    __tablename__ = "agencies"

    agency_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.user_id", ondelete="CASCADE"), unique=True, nullable=False
    )
    agency_name: Mapped[str | None] = mapped_column(String(150))
    description: Mapped[str | None] = mapped_column(Text)
    logo: Mapped[str | None] = mapped_column(String(255))
    website: Mapped[str | None] = mapped_column(String(255))
    location: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    user: Mapped[User] = relationship(back_populates="agency")


class AgencyCreator(Base):
    """Consent-based association linking agencies to creators with visibility scopes."""

    __tablename__ = "agency_creators"

    agency_id: Mapped[int] = mapped_column(
        ForeignKey("agencies.agency_id", ondelete="CASCADE"), primary_key=True
    )
    creator_id: Mapped[int] = mapped_column(
        ForeignKey("creators.creator_id", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="requested", server_default="accepted")
    visibility_scopes: Mapped[list[str] | None] = mapped_column(JSON)
    requested_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    responded_at: Mapped[datetime | None] = mapped_column(DateTime)
    added_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())


class SocialAccount(Base):
    """Connected social media channel belonging to a creator."""

    __tablename__ = "social_accounts"
    __table_args__ = (
        UniqueConstraint("creator_id", "platform", "platform_user_id", name="uq_creator_social_platform_user"),
    )

    account_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    creator_id: Mapped[int] = mapped_column(
        ForeignKey("creators.creator_id", ondelete="CASCADE"), nullable=False
    )
    platform: Mapped[str] = mapped_column(String(50), nullable=False)  # youtube, instagram, etc.
    username: Mapped[str | None] = mapped_column(String(100))
    platform_user_id: Mapped[str] = mapped_column(String(255), nullable=False)
    followers: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    access_token: Mapped[str | None] = mapped_column(Text)
    refresh_token: Mapped[str | None] = mapped_column(Text)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    connected_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    # Lifetime channel totals straight from the platform API (YouTube: statistics.viewCount / videoCount)
    total_views: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    video_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    is_live: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime)

    creator: Mapped[Creator] = relationship(back_populates="social_accounts")
    posts: Mapped[list["Post"]] = relationship(
        back_populates="social_account", cascade="all, delete-orphan"
    )
    audience_records: Mapped[list["AudienceAnalytics"]] = relationship(
        back_populates="social_account", cascade="all, delete-orphan"
    )


class Post(Base):
    """Individual content item (video, reel, short, etc.) fetched from a social account."""

    __tablename__ = "posts"
    __table_args__ = (
        UniqueConstraint("account_id", "platform_post_id", name="uq_account_platform_post"),
    )

    post_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("social_accounts.account_id", ondelete="CASCADE"), nullable=False
    )
    platform_post_id: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str | None] = mapped_column(String(50))  # video, reel, short
    caption: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    transcript: Mapped[str | None] = mapped_column(Text)
    hashtags: Mapped[str | None] = mapped_column(Text)
    thumbnail_url: Mapped[str | None] = mapped_column(String(255))
    post_url: Mapped[str | None] = mapped_column(Text)
    moderation_status: Mapped[str] = mapped_column(String(20), nullable=False, default="approved", server_default="approved")
    published_at: Mapped[datetime | None] = mapped_column(DateTime)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    social_account: Mapped[SocialAccount] = relationship(back_populates="posts")
    analytics: Mapped["PostAnalytics | None"] = relationship(
        back_populates="post", uselist=False, cascade="all, delete-orphan"
    )


class PostAnalytics(Base):
    """Engagement and reach metrics for a single Post."""

    __tablename__ = "post_analytics"

    analytics_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    post_id: Mapped[int] = mapped_column(
        ForeignKey("posts.post_id", ondelete="CASCADE"), unique=True, nullable=False
    )
    views: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    likes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    comments: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    shares: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    saves: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reach: Mapped[int | None] = mapped_column(BigInteger)
    impressions: Mapped[int | None] = mapped_column(BigInteger)
    watch_time: Mapped[float | None] = mapped_column(Float)
    engagement_rate: Mapped[float | None] = mapped_column(Float)
    recorded_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    post: Mapped[Post] = relationship(back_populates="analytics")


class AudienceAnalytics(Base):
    """Daily audience snapshot (followers, demographics, active hours) for a SocialAccount."""

    __tablename__ = "audience_analytics"
    __table_args__ = (
        UniqueConstraint("account_id", "date", name="uq_account_audience_date"),
    )

    audience_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("social_accounts.account_id", ondelete="CASCADE"), nullable=False
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    followers: Mapped[int | None] = mapped_column(Integer)
    following: Mapped[int | None] = mapped_column(Integer)
    impressions: Mapped[int | None] = mapped_column(BigInteger)
    reach: Mapped[int | None] = mapped_column(BigInteger)
    profile_visits: Mapped[int | None] = mapped_column(Integer)
    male_percentage: Mapped[float | None] = mapped_column(Float)
    female_percentage: Mapped[float | None] = mapped_column(Float)
    top_location: Mapped[str | None] = mapped_column(String(100))
    active_hours: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    social_account: Mapped[SocialAccount] = relationship(back_populates="audience_records")


class RevenueEntry(Base):
    """Income record tracked by a user across sponsorships, ads, affiliates, etc."""

    __tablename__ = "revenues"

    revenue_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(String(50), nullable=False)  # sponsorship, ad_revenue, affiliate, brand_collab, subscription
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    platform: Mapped[str] = mapped_column(String(50), nullable=False, default="YouTube")
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="paid")  # paid, pending
    earned_at: Mapped[date] = mapped_column(Date, nullable=False, default=date.today)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())


class Notification(Base):
    """In-app notification message for a user."""

    __tablename__ = "notifications"

    notification_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False, default="performance")
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())


class ContentEmbedding(Base):
    """Vector embedding chunk for a user's post content used in semantic search / AI RAG."""

    __tablename__ = "content_embeddings"

    embedding_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    post_id: Mapped[int | None] = mapped_column(
        ForeignKey("posts.post_id", ondelete="CASCADE"), nullable=True, index=True
    )
    chunk_text: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict | None] = mapped_column(JSON)
    embedding_model: Mapped[str] = mapped_column(
        String(100), nullable=False, default="local-hash-384", server_default="local-hash-384"
    )
    embedding: Mapped[list[float]] = mapped_column(Vector(384), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )


class AiIndexJob(Base):
    """Background RAG indexing job status and error tracking."""

    __tablename__ = "ai_index_jobs"

    job_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", server_default="queued")
    embedding_model: Mapped[str | None] = mapped_column(String(100))
    indexed_chunks: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)


class Campaign(Base):
    """Brand/marketing campaign owned by a marketing_team user."""

    __tablename__ = "campaigns"

    campaign_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    marketing_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    brief: Mapped[str] = mapped_column(Text, nullable=False)
    budget_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"), server_default="0")
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    platforms: Mapped[list[str] | None] = mapped_column(JSON)
    deliverables: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", server_default="active")
    moderation_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="approved", server_default="approved"
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )


class CampaignInvite(Base):
    """Invitation from a marketing team to a creator (directly or via their agency)."""

    __tablename__ = "campaign_invites"
    __table_args__ = (UniqueConstraint("campaign_id", "creator_id", name="uq_campaign_creator_invite"),)

    invite_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(
        ForeignKey("campaigns.campaign_id", ondelete="CASCADE"), nullable=False
    )
    creator_id: Mapped[int] = mapped_column(
        ForeignKey("creators.creator_id", ondelete="CASCADE"), nullable=False, index=True
    )
    agency_id: Mapped[int | None] = mapped_column(
        ForeignKey("agencies.agency_id", ondelete="SET NULL"), nullable=True
    )
    invited_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True
    )
    agreed_rate_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"), server_default="0")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", server_default="pending")
    note: Mapped[str | None] = mapped_column(Text)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())


class CampaignPost(Base):
    """Published creator post linked to a campaign for live performance attribution."""

    __tablename__ = "campaign_posts"
    __table_args__ = (UniqueConstraint("campaign_id", "post_id", name="uq_campaign_post"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(
        ForeignKey("campaigns.campaign_id", ondelete="CASCADE"), nullable=False, index=True
    )
    post_id: Mapped[int] = mapped_column(
        ForeignKey("posts.post_id", ondelete="CASCADE"), nullable=False
    )
    creator_id: Mapped[int] = mapped_column(
        ForeignKey("creators.creator_id", ondelete="CASCADE"), nullable=False
    )
    submitted_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())


class CampaignPayout(Base):
    """Payout record for a creator's campaign deliverable; marking paid creates a RevenueEntry."""

    __tablename__ = "campaign_payouts"

    payout_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(
        ForeignKey("campaigns.campaign_id", ondelete="CASCADE"), nullable=False, index=True
    )
    creator_id: Mapped[int] = mapped_column(
        ForeignKey("creators.creator_id", ondelete="CASCADE"), nullable=False, index=True
    )
    amount_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", server_default="pending")
    revenue_entry_id: Mapped[int | None] = mapped_column(
        ForeignKey("revenues.revenue_id", ondelete="SET NULL"), nullable=True
    )
    paid_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())


class AuditLog(Base):
    """Immutable audit trail for sensitive actions across roles."""

    __tablename__ = "audit_logs"

    log_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True
    )
    actor_role: Mapped[str | None] = mapped_column(String(50))
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    target_type: Mapped[str] = mapped_column(String(50), nullable=False)
    target_id: Mapped[str | None] = mapped_column(String(64))
    metadata_json: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())


