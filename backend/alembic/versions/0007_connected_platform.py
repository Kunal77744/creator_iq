"""Phase 2 domain model: campaigns, invites, posts, payouts, agency consent, verification, audit_logs.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-15

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0007"
down_revision: Union[str, Sequence[str], None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add campaign workflow tables, agency consent columns, user verification, and audit_logs."""
    op.add_column("users", sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column(
        "posts",
        sa.Column("moderation_status", sa.String(length=20), nullable=False, server_default="approved"),
    )

    # Migrate existing agency_creators rows to accepted consent links
    op.add_column(
        "agency_creators",
        sa.Column("status", sa.String(length=20), nullable=False, server_default="accepted"),
    )
    op.add_column("agency_creators", sa.Column("visibility_scopes", sa.JSON(), nullable=True))
    op.add_column(
        "agency_creators",
        sa.Column("requested_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.add_column("agency_creators", sa.Column("responded_at", sa.DateTime(), nullable=True))

    op.create_table(
        "campaigns",
        sa.Column("campaign_id", sa.Integer(), primary_key=True),
        sa.Column("marketing_user_id", sa.Integer(), sa.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(length=150), nullable=False),
        sa.Column("brief", sa.Text(), nullable=False),
        sa.Column("budget_inr", sa.Float(), nullable=False, server_default="0"),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("platforms", sa.JSON(), nullable=True),
        sa.Column("deliverables", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="active"),
        sa.Column("moderation_status", sa.String(length=20), nullable=False, server_default="approved"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_campaigns_marketing_user_id", "campaigns", ["marketing_user_id"])

    op.create_table(
        "campaign_invites",
        sa.Column("invite_id", sa.Integer(), primary_key=True),
        sa.Column("campaign_id", sa.Integer(), sa.ForeignKey("campaigns.campaign_id", ondelete="CASCADE"), nullable=False),
        sa.Column("creator_id", sa.Integer(), sa.ForeignKey("creators.creator_id", ondelete="CASCADE"), nullable=False),
        sa.Column("agency_id", sa.Integer(), sa.ForeignKey("agencies.agency_id", ondelete="SET NULL"), nullable=True),
        sa.Column("invited_by_user_id", sa.Integer(), sa.ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("agreed_rate_inr", sa.Float(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("responded_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("campaign_id", "creator_id", name="uq_campaign_creator_invite"),
    )
    op.create_index("ix_campaign_invites_creator_id", "campaign_invites", ["creator_id"])

    op.create_table(
        "campaign_posts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("campaign_id", sa.Integer(), sa.ForeignKey("campaigns.campaign_id", ondelete="CASCADE"), nullable=False),
        sa.Column("post_id", sa.Integer(), sa.ForeignKey("posts.post_id", ondelete="CASCADE"), nullable=False),
        sa.Column("creator_id", sa.Integer(), sa.ForeignKey("creators.creator_id", ondelete="CASCADE"), nullable=False),
        sa.Column("submitted_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("campaign_id", "post_id", name="uq_campaign_post"),
    )
    op.create_index("ix_campaign_posts_campaign_id", "campaign_posts", ["campaign_id"])

    op.create_table(
        "campaign_payouts",
        sa.Column("payout_id", sa.Integer(), primary_key=True),
        sa.Column("campaign_id", sa.Integer(), sa.ForeignKey("campaigns.campaign_id", ondelete="CASCADE"), nullable=False),
        sa.Column("creator_id", sa.Integer(), sa.ForeignKey("creators.creator_id", ondelete="CASCADE"), nullable=False),
        sa.Column("amount_inr", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("revenue_entry_id", sa.Integer(), sa.ForeignKey("revenues.revenue_id", ondelete="SET NULL"), nullable=True),
        sa.Column("paid_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_campaign_payouts_campaign_id", "campaign_payouts", ["campaign_id"])
    op.create_index("ix_campaign_payouts_creator_id", "campaign_payouts", ["creator_id"])

    op.create_table(
        "audit_logs",
        sa.Column("log_id", sa.Integer(), primary_key=True),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True),
        sa.Column("actor_role", sa.String(length=50), nullable=True),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("target_type", sa.String(length=50), nullable=False),
        sa.Column("target_id", sa.String(length=64), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])


def downgrade() -> None:
    """Revert Phase 2 tables and columns."""
    op.drop_index("ix_audit_logs_created_at", table_name="audit_logs")
    op.drop_table("audit_logs")

    op.drop_index("ix_campaign_payouts_creator_id", table_name="campaign_payouts")
    op.drop_index("ix_campaign_payouts_campaign_id", table_name="campaign_payouts")
    op.drop_table("campaign_payouts")

    op.drop_index("ix_campaign_posts_campaign_id", table_name="campaign_posts")
    op.drop_table("campaign_posts")

    op.drop_index("ix_campaign_invites_creator_id", table_name="campaign_invites")
    op.drop_table("campaign_invites")

    op.drop_index("ix_campaigns_marketing_user_id", table_name="campaigns")
    op.drop_table("campaigns")

    op.drop_column("agency_creators", "responded_at")
    op.drop_column("agency_creators", "requested_at")
    op.drop_column("agency_creators", "visibility_scopes")
    op.drop_column("agency_creators", "status")

    op.drop_column("posts", "moderation_status")
    op.drop_column("users", "is_verified")
