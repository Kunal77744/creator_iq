"""Notification endpoints for listing alerts and marking notifications as read."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user
from ..models import Notification, User

router = APIRouter(prefix="/notifications", tags=["Notifications & Alerts"])


@router.get("")
def list_notifications(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Return all notifications for the current user along with the unread count."""
    rows = db.scalars(
        select(Notification)
        .where(Notification.user_id == current_user.user_id)
        .order_by(Notification.notification_id.desc())
    ).all()
    unread = sum(1 for r in rows if not r.is_read)
    return {
        "unread_count": unread,
        "items": [
            {
                "notification_id": r.notification_id,
                "title": r.title,
                "message": r.message,
                "category": r.category,
                "is_read": r.is_read,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
    }


@router.patch("/{notification_id}/read")
def mark_read(notification_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Mark a single notification owned by the current user as read."""
    row = db.scalar(
        select(Notification).where(
            Notification.notification_id == notification_id, Notification.user_id == current_user.user_id
        )
    )
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notification not found")
    row.is_read = True
    db.commit()
    return {"status": "ok"}


@router.post("/read-all")
def mark_all_read(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Mark all notifications for the current user as read."""
    db.execute(
        update(Notification).where(Notification.user_id == current_user.user_id).values(is_read=True)
    )
    db.commit()
    return {"status": "ok"}
