"""LinkedIn OAuth 2.0 and profile service for CreatorIQ.
Handles OAuth URL generation, access token exchange, and user profile data fetching.
"""
from datetime import datetime, timedelta, timezone
import json
import urllib.parse
import urllib.request
import urllib.error
import logging
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import LINKEDIN_CLIENT_ID, LINKEDIN_CLIENT_SECRET, LINKEDIN_REDIRECT_URI
from ..core.crypto import decrypt_token, encrypt_token
from ..models import AudienceAnalytics, SocialAccount

log = logging.getLogger(__name__)

# LinkedIn OAuth URLs
AUTH_URL = "https://www.linkedin.com/oauth/v2/authorization"
TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
USERINFO_URL = "https://api.linkedin.com/v2/userinfo"


class LinkedInAPIError(Exception):
    """Raised when a LinkedIn OAuth or UserInfo API call fails."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.message = message
        self.status = status


def get_linkedin_login_url(state: str) -> str:
    """Generates the official LinkedIn OAuth login URL."""
    params = {
        "response_type": "code",
        "client_id": LINKEDIN_CLIENT_ID,
        "redirect_uri": LINKEDIN_REDIRECT_URI,
        "state": state,
        "scope": "openid profile email",
    }
    return f"{AUTH_URL}?{urllib.parse.urlencode(params)}"


def exchange_code_for_token(code: str) -> dict:
    """Exchanges authorization code for access token with LinkedIn."""
    # Form-encode the OAuth2 authorization_code exchange payload
    data = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "code": code,
        "client_id": LINKEDIN_CLIENT_ID,
        "client_secret": LINKEDIN_CLIENT_SECRET,
        "redirect_uri": LINKEDIN_REDIRECT_URI,
    }).encode("utf-8")

    req = urllib.request.Request(
        TOKEN_URL,
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    # Call LinkedIn token endpoint and surface errors as LinkedInAPIError
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        log.error("LinkedIn token exchange error %s: %s", e.code, body)
        raise LinkedInAPIError(f"LinkedIn authorization failed: {body}", status=502)
    except Exception as e:
        raise LinkedInAPIError(f"Could not connect to LinkedIn: {e}", status=502)


def fetch_linkedin_userinfo(access_token: str) -> dict:
    """Fetches user profile info from LinkedIn OpenID UserInfo endpoint."""
    # Decrypt if a stored token was passed; raw OAuth tokens pass through unchanged.
    raw_token = decrypt_token(access_token)
    # Authenticate with Bearer access token and fetch OpenID profile claims
    req = urllib.request.Request(
        USERINFO_URL,
        headers={"Authorization": f"Bearer {raw_token}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        raise LinkedInAPIError(f"LinkedIn profile fetch failed: {body}", status=502)
    except Exception as e:
        raise LinkedInAPIError(f"Could not fetch LinkedIn profile: {e}", status=502)


def sync_linkedin_to_db(
    creator_id: int,
    userinfo: dict,
    access_token: str,
    expires_in: int,
    db: Session,
    refresh_token: str | None = None,
) -> SocialAccount:
    """Creates or updates a real LinkedIn SocialAccount linked to creator."""
    from datetime import date
    sub_id = userinfo.get("sub", "")
    name = userinfo.get("name") or (f"{userinfo.get('given_name', '')} {userinfo.get('family_name', '')}").strip() or "LinkedIn Creator"

    # Migration 0005 scopes social_accounts uniqueness per creator, so do not delete other creators' accounts.

    account = db.scalars(
        select(SocialAccount).where(
            SocialAccount.creator_id == creator_id,
            SocialAccount.platform == "linkedin",
        )
    ).first()

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    expires_at = (
        (datetime.now(timezone.utc) + timedelta(seconds=int(expires_in))).replace(tzinfo=None)
        if expires_in
        else None
    )
    enc_access = encrypt_token(access_token) if access_token else None
    enc_refresh = encrypt_token(refresh_token) if refresh_token else None
    # Real data only: no fake posts, no synthetic follower count
    followers = 0
    posts_count = len(account.posts) if account else 0
    total_views = 0

    if not account:
        account = SocialAccount(
            creator_id=creator_id,
            platform="linkedin",
            username=name,
            platform_user_id=sub_id or f"li_{creator_id}",
            followers=followers,
            access_token=enc_access,
            refresh_token=enc_refresh,
            token_expires_at=expires_at,
            is_active=True,
            is_live=True,
            total_views=total_views,
            video_count=posts_count,
            last_synced_at=now,
        )
        db.add(account)
        db.flush()
    else:
        account.username = name
        account.platform_user_id = sub_id or account.platform_user_id
        account.followers = followers
        account.access_token = enc_access
        if enc_refresh is not None:
            account.refresh_token = enc_refresh
        account.token_expires_at = expires_at
        account.total_views = total_views
        account.video_count = posts_count
        account.is_active = True
        account.is_live = True
        account.last_synced_at = now

    today = date.today()
    snap = db.scalars(
        select(AudienceAnalytics).where(
            AudienceAnalytics.account_id == account.account_id,
            AudienceAnalytics.date == today,
        )
    ).first()
    if not snap:
        snap = AudienceAnalytics(account_id=account.account_id, date=today)
        db.add(snap)
    snap.followers = account.followers

    db.commit()
    db.refresh(account)
    return account
