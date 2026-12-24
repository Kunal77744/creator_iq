"""Authentication endpoints for registration, password login, current user lookup, and LinkedIn OAuth."""

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import RedirectResponse
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.rate_limit import rate_limit
from ..database import get_db
from ..deps import get_current_user, require_roles
from ..models import Agency, Creator, User
from ..roles import AGENCY, CREATOR, ROLE_LABELS
from ..schemas import RegisterRequest, TokenOut, UserOut
from ..security import create_access_token, hash_password, verify_password
from ..services.audit import record_audit_log
from ..services.linkedin import (
    exchange_code_for_token,
    fetch_linkedin_userinfo,
    get_linkedin_login_url,
    sync_linkedin_to_db,
)

router = APIRouter(prefix="/auth", tags=["Auth"])


def to_user_out(user: User) -> UserOut:
    """Convert a User ORM model into the public UserOut schema."""
    return UserOut(
        user_id=user.user_id,
        name=user.name,
        email=user.email,
        role=user.role,
        role_label=ROLE_LABELS[user.role],
        is_active=user.is_active,
        is_verified=bool(getattr(user, "is_verified", False)),
        created_at=user.created_at,
    )


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED, dependencies=[Depends(rate_limit("register", limit=15, window_seconds=60))])
def register(data: RegisterRequest, db: Session = Depends(get_db)):
    """Register a new user account and create its matching Creator or Agency profile."""
    email = data.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, detail="An account with this email already exists")

    # Agency and marketing team public signups start unverified until an admin approves them
    is_verified = data.role == CREATOR
    user = User(
        name=data.name,
        email=email,
        password_hash=hash_password(data.password),
        role=data.role,
        is_verified=is_verified,
    )
    if data.role == CREATOR:
        user.creator = Creator()
    elif data.role == AGENCY:
        user.agency = Agency()

    db.add(user)
    try:
        db.flush()
        record_audit_log(
            db,
            actor=user,
            action="user.registered",
            target_type="user",
            target_id=user.user_id,
            metadata={"role": user.role, "is_verified": is_verified},
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail="An account with this email already exists")
    db.refresh(user)
    return to_user_out(user)


@router.post("/login", response_model=TokenOut, dependencies=[Depends(rate_limit("login", limit=30, window_seconds=60))])
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    """Authenticate with email/password and return a JWT access token."""
    # OAuth2 password flow: the form field "username" carries the email.
    user = db.scalar(select(User).where(User.email == form.username.strip().lower()))
    if user is None or not verify_password(form.password, user.password_hash):
        # Same message for "no such user" and "wrong password" so emails cannot be probed.
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="This account is disabled")

    return TokenOut(access_token=create_access_token(user.user_id, user.role), user=to_user_out(user))


@router.get("/me", response_model=UserOut)
def me(current_user: User = Depends(get_current_user)):
    """Return the currently authenticated user's profile."""
    return to_user_out(current_user)


# ---------------- LinkedIn OAuth Flow ----------------

@router.get("/linkedin/login")
def linkedin_login(current_user: User = Depends(require_roles(CREATOR))):
    """Initiates LinkedIn OAuth login using a short-lived opaque state nonce (never raw session JWT)."""
    import secrets
    from ..core.redis import cache_set

    nonce = secrets.token_urlsafe(24)
    cache_set(f"linkedin_oauth_state:{nonce}", {"user_id": current_user.user_id}, ttl_seconds=600)
    return {"auth_url": get_linkedin_login_url(state=nonce)}


@router.get("/linkedin/callback")
def linkedin_callback(code: str, state: str, db: Session = Depends(get_db)):
    """Receives OAuth code from LinkedIn, validates state nonce, and stores account."""
    from ..config import FRONTEND_ORIGIN
    from ..core.redis import cache_delete, cache_get

    frontend_base = FRONTEND_ORIGIN.split(",")[0].strip().rstrip("/") or "http://localhost:5173"
    state_data = cache_get(f"linkedin_oauth_state:{state}")
    if not isinstance(state_data, dict) or not state_data.get("user_id"):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired OAuth state")
    cache_delete(f"linkedin_oauth_state:{state}")

    user_id = int(state_data["user_id"])
    user = db.get(User, user_id)
    if not user or not user.is_active or user.role != CREATOR:
        return RedirectResponse(f"{frontend_base}/#/dashboard?linkedin_error=User+not+found")

    from ..models import Creator
    creator = db.scalar(select(Creator).where(Creator.user_id == user.user_id))
    if not creator:
        creator = Creator(user_id=user.user_id, creator_name=user.name, bio="Digital content creator & storyteller.")
        db.add(creator)
        db.commit()
        db.refresh(creator)

    # Exchange the OAuth code for an access token, fetch profile info, and sync to DB
    try:
        token_data = exchange_code_for_token(code)
        access_token = token_data.get("access_token")
        expires_in = token_data.get("expires_in", 5184000)
        userinfo = fetch_linkedin_userinfo(access_token)
        sync_linkedin_to_db(
            creator.creator_id,
            userinfo,
            access_token,
            expires_in,
            db,
            refresh_token=token_data.get("refresh_token"),
        )
    except Exception:
        return RedirectResponse(f"{frontend_base}/#/dashboard?linkedin_error=oauth_failed")

    # Redirect to frontend dashboard with success flag
    return RedirectResponse(f"{frontend_base}/#/dashboard?linkedin_synced=true")
