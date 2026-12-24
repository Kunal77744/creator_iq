"""Migrate monetary columns from Float to Numeric(12, 2).

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-24

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0008"
down_revision: Union[str, Sequence[str], None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_MONETARY_COLUMNS = (
    ("revenues", "amount", False),
    ("campaigns", "budget_inr", False),
    ("campaign_invites", "agreed_rate_inr", False),
    ("campaign_payouts", "amount_inr", False),
)


def upgrade() -> None:
    """Convert Float monetary columns to exact Numeric(12, 2)."""
    for table, col, nullable in _MONETARY_COLUMNS:
        op.alter_column(
            table,
            col,
            existing_type=sa.Float(),
            type_=sa.Numeric(12, 2),
            existing_nullable=nullable,
            postgresql_using=f"{col}::numeric(12,2)",
        )


def downgrade() -> None:
    """Revert Numeric(12, 2) monetary columns back to Float."""
    for table, col, nullable in reversed(_MONETARY_COLUMNS):
        op.alter_column(
            table,
            col,
            existing_type=sa.Numeric(12, 2),
            type_=sa.Float(),
            existing_nullable=nullable,
            postgresql_using=f"{col}::double precision",
        )
