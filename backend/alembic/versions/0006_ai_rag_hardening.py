"""AI/RAG hardening: embedding_model tracking, HNSW index, post text fields, and ai_index_jobs.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-15

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0006"
down_revision: Union[str, Sequence[str], None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add embedding_model + HNSW index, post description/transcript, and ai_index_jobs table."""
    op.add_column("posts", sa.Column("description", sa.Text(), nullable=True))
    op.add_column("posts", sa.Column("transcript", sa.Text(), nullable=True))

    op.add_column(
        "content_embeddings",
        sa.Column("embedding_model", sa.String(length=100), nullable=False, server_default="local-hash-384"),
    )
    op.add_column(
        "content_embeddings",
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_content_embeddings_user_model",
        "content_embeddings",
        ["user_id", "embedding_model"],
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_content_embeddings_embedding_hnsw "
        "ON content_embeddings USING hnsw (embedding vector_cosine_ops);"
    )

    op.create_table(
        "ai_index_jobs",
        sa.Column("job_id", sa.String(length=36), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="queued"),
        sa.Column("embedding_model", sa.String(length=100), nullable=True),
        sa.Column("indexed_chunks", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_ai_index_jobs_user_id", "ai_index_jobs", ["user_id"])


def downgrade() -> None:
    """Revert ai_index_jobs, content_embeddings model tracking/index, and post text fields."""
    op.drop_index("ix_ai_index_jobs_user_id", table_name="ai_index_jobs")
    op.drop_table("ai_index_jobs")

    op.execute("DROP INDEX IF EXISTS ix_content_embeddings_embedding_hnsw;")
    op.drop_index("ix_content_embeddings_user_model", table_name="content_embeddings")
    op.drop_column("content_embeddings", "updated_at")
    op.drop_column("content_embeddings", "embedding_model")

    op.drop_column("posts", "transcript")
    op.drop_column("posts", "description")
