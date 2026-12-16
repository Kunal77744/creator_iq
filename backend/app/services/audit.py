"""Shared audit logging helper for recording sensitive actions across roles."""

from typing import Any, Optional

from sqlalchemy.orm import Session

from ..models import AuditLog, User


def record_audit_log(
    db: Session,
    *,
    actor: Optional[User],
    action: str,
    target_type: str,
    target_id: Optional[str | int] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> AuditLog:
    """Append an AuditLog entry in the current database session."""
    entry = AuditLog(
        actor_user_id=actor.user_id if actor else None,
        actor_role=actor.role if actor else None,
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        metadata_json=metadata,
    )
    db.add(entry)
    return entry
