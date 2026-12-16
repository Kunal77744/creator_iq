"""Creator profile endpoints for viewing and updating creator metadata."""

from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user, require_roles
from ..models import Agency, AgencyCreator, Creator, User
from ..roles import ADMIN, AGENCY, CREATOR
from ..schemas import CreatorOut, CreatorUpdate
from ..services.audit import record_audit_log

router = APIRouter(prefix="/creators", tags=["Creator profile"])


def _own_creator(user: User, db: Session) -> Creator:
    """Return the logged-in user's Creator row, creating an empty one if missing."""
    creator = db.scalar(select(Creator).where(Creator.user_id == user.user_id))
    if creator is None:  # e.g. an admin switched this user to Creator before a profile existed
        creator = Creator(user_id=user.user_id)
        db.add(creator)
        db.commit()
        db.refresh(creator)
    return creator


def _get_or_404(creator_id: int, db: Session) -> Creator:
    """Fetch a Creator by ID or raise 404 if not found."""
    creator = db.get(Creator, creator_id)
    if creator is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Creator profile not found")
    return creator


def _apply(creator: Creator, data: CreatorUpdate, db: Session) -> Creator:
    """Apply partial updates from CreatorUpdate to the Creator record and commit."""
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(creator, field, value)
    db.commit()
    db.refresh(creator)
    return creator


@router.get("/me", response_model=CreatorOut)
def get_my_profile(user: User = Depends(require_roles(CREATOR)), db: Session = Depends(get_db)):
    """Return the current creator user's profile."""
    return _own_creator(user, db)


@router.put("/me", response_model=CreatorOut)
def update_my_profile(
    data: CreatorUpdate, user: User = Depends(require_roles(CREATOR)), db: Session = Depends(get_db)
):
    """Only the fields sent in the body are changed."""
    return _apply(_own_creator(user, db), data, db)


class AgencyRequestResponse(BaseModel):
    action: Literal["accept", "decline", "revoke"]
    visibility_scopes: Optional[list[Literal["analytics", "campaigns", "revenue"]]] = Field(default=None)


@router.get("/me/agency-requests")
def list_agency_requests(user: User = Depends(require_roles(CREATOR)), db: Session = Depends(get_db)):
    """List incoming/active/revoked agency link requests for the logged-in creator."""
    creator = _own_creator(user, db)
    links = db.scalars(
        select(AgencyCreator).where(AgencyCreator.creator_id == creator.creator_id)
    ).all()
    out = []
    for link in links:
        agency = db.get(Agency, link.agency_id)
        out.append({
            "agency_id": link.agency_id,
            "agency_name": agency.agency_name if agency else f"Agency #{link.agency_id}",
            "status": link.status,
            "visibility_scopes": link.visibility_scopes or ["analytics", "campaigns", "revenue"],
            "requested_at": link.requested_at.isoformat() if link.requested_at else None,
            "responded_at": link.responded_at.isoformat() if link.responded_at else None,
        })
    return out


@router.post("/me/agency-requests/{agency_id}/respond")
def respond_to_agency_request(
    agency_id: int,
    body: AgencyRequestResponse,
    user: User = Depends(require_roles(CREATOR)),
    db: Session = Depends(get_db),
):
    """Creator accepts, declines, or revokes an agency link request and sets visibility scopes."""
    creator = _own_creator(user, db)
    link = db.get(AgencyCreator, (agency_id, creator.creator_id))
    if not link:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Agency request not found")

    status_map = {"accept": "accepted", "decline": "revoked", "revoke": "revoked"}
    link.status = status_map[body.action]
    link.responded_at = datetime.now(timezone.utc)
    if body.visibility_scopes is not None:
        link.visibility_scopes = list(dict.fromkeys(body.visibility_scopes))
    elif link.visibility_scopes is None:
        link.visibility_scopes = ["analytics", "campaigns", "revenue"]

    record_audit_log(
        db,
        actor=user,
        action=f"agency_link.{link.status}",
        target_type="agency_creator",
        target_id=f"{agency_id}:{creator.creator_id}",
        metadata={"visibility_scopes": link.visibility_scopes},
    )
    db.commit()
    return {
        "agency_id": link.agency_id,
        "creator_id": link.creator_id,
        "status": link.status,
        "visibility_scopes": link.visibility_scopes,
    }


@router.get("/{creator_id}", response_model=CreatorOut)
def get_creator(creator_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Allowed: the creator themself, an admin, or an agency whose link request was accepted."""
    creator = _get_or_404(creator_id, db)
    if user.user_id == creator.user_id or user.role == ADMIN:
        return creator
    if user.role == AGENCY:
        agency = db.scalar(select(Agency).where(Agency.user_id == user.user_id))
        linked = agency and db.get(AgencyCreator, (agency.agency_id, creator.creator_id))
        if linked and linked.status == "accepted":
            return creator
    raise HTTPException(status.HTTP_403_FORBIDDEN, detail="You cannot access this creator's profile")


@router.put("/{creator_id}", response_model=CreatorOut)
def update_creator(
    creator_id: int, data: CreatorUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Allowed: the creator themself or an admin."""
    creator = _get_or_404(creator_id, db)
    if user.user_id != creator.user_id and user.role != ADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="You can only edit your own profile")
    return _apply(creator, data, db)
