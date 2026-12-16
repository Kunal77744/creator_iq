"""Background Celery tasks for CreatorIQ."""
from datetime import datetime, timezone
import logging

from sqlalchemy import select

from ..ai.llm import EmbeddingProviderError
from ..ai.rag.ingestion import index_creator_content
from ..core.redis import cache_delete_prefix
from ..database import SessionLocal
from ..models import AiIndexJob, SocialAccount
from ..services.youtube import sync_youtube_channel_to_db
from .celery_app import celery_app

log = logging.getLogger("creatoriq.workers")


@celery_app.task(name="app.workers.tasks.sync_all_youtube_channels_task")
def sync_all_youtube_channels_task() -> dict:
    """Re-sync all live YouTube accounts in PostgreSQL and invalidate cached analytics."""
    synced = 0
    errors: list[str] = []
    with SessionLocal() as db:
        accounts = db.scalars(
            select(SocialAccount).where(
                SocialAccount.platform == "youtube",
                SocialAccount.is_live.is_(True),
            )
        ).all()
        for acc in accounts:
            try:
                sync_youtube_channel_to_db(db, acc.creator_id, acc.username or acc.platform_user_id)
                synced += 1
            except Exception as exc:
                db.rollback()
                log.warning("Celery YouTube sync failed for %s: %s", acc.username, exc)
                errors.append(str(exc))
    if synced:
        cache_delete_prefix("analytics:overview:")
    return {"synced": synced, "errors": errors}


def run_index_job(job_id: str, user_id: int) -> dict:
    """Execute a RAG indexing job and persist status/metrics/errors to ai_index_jobs."""
    with SessionLocal() as db:
        job = db.get(AiIndexJob, job_id)
        if not job:
            return {"job_id": job_id, "status": "failed", "error_message": "Job not found"}
        job.status = "running"
        db.commit()

        try:
            count, model_name = index_creator_content(db, user_id)
            job.status = "completed"
            job.indexed_chunks = count
            job.embedding_model = model_name
            job.error_message = None
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
            return {
                "job_id": job_id,
                "status": "completed",
                "indexed_chunks": count,
                "embedding_model": model_name,
            }
        except EmbeddingProviderError as exc:
            db.rollback()
            job = db.get(AiIndexJob, job_id)
            if job:
                job.status = "failed"
                job.error_message = str(exc)
                job.completed_at = datetime.now(timezone.utc)
                db.commit()
            log.error("RAG indexing failed for user %s (job %s): %s", user_id, job_id, exc)
            return {"job_id": job_id, "status": "failed", "error_message": str(exc)}
        except Exception as exc:
            db.rollback()
            job = db.get(AiIndexJob, job_id)
            if job:
                job.status = "failed"
                job.error_message = str(exc)
                job.completed_at = datetime.now(timezone.utc)
                db.commit()
            log.exception("Unexpected RAG indexing error for user %s (job %s)", user_id, job_id)
            return {"job_id": job_id, "status": "failed", "error_message": str(exc)}


@celery_app.task(name="app.workers.tasks.index_creator_content_task")
def index_creator_content_task(job_id: str, user_id: int) -> dict:
    """Celery task wrapper for background RAG content indexing."""
    return run_index_job(job_id, user_id)


@celery_app.task(name="app.workers.tasks.reset_demo_accounts_task")
def reset_demo_accounts_task() -> dict:
    """Periodically ensure seeded demo accounts remain active, verified, and with Demo@1234 password."""
    from ..models import User
    from ..security import hash_password
    from ..seed import DEMO_PASSWORD, DEMO_USERS, seed_demo_users

    reset_count = 0
    with SessionLocal() as db:
        seed_demo_users(db)
        for name, email, role in DEMO_USERS:
            user = db.scalar(select(User).where(User.email == email))
            if user:
                user.name = name
                user.role = role
                user.is_active = True
                user.is_verified = True
                user.password_hash = hash_password(DEMO_PASSWORD)
                reset_count += 1
        db.commit()
    return {"reset_accounts": reset_count}
