"""Instagram live profile and analytics service using RapidAPI.
Fetches live followers, media count, bio, and latest posts for any public Instagram creator handle.
"""
from datetime import datetime, date, timezone
import json
import logging
import urllib.request
import urllib.error
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import RAPIDAPI_KEY
from ..models import AudienceAnalytics, SocialAccount

log = logging.getLogger(__name__)

RAPIDAPI_HOST = "instagram-scraper-stable-api.p.rapidapi.com"
PROFILE_URL = "https://instagram-scraper-stable-api.p.rapidapi.com/ig_get_fb_profile.php"


class InstagramAPIError(Exception):
    """Raised when the RapidAPI Instagram request fails or returns an invalid profile."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.message = message
        self.status = status


def fetch_instagram_profile(username_or_url: str) -> dict:
    """Fetches real-time profile data from Instagram via RapidAPI."""
    # Ensure RapidAPI key is configured before making an outbound call
    if not RAPIDAPI_KEY:
        raise InstagramAPIError("RAPIDAPI_KEY is not configured.", 503)
    clean_user = username_or_url.strip().lstrip("@")

    # Multipart form data boundary
    boundary = "----WebKitFormBoundary7MA4YWxkTrZu0gW"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="data"\r\n\r\nbasic\r\n'
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="username_or_url"\r\n\r\n{clean_user}\r\n'
        f"--{boundary}--\r\n"
    ).encode("utf-8")

    # Build RapidAPI HTTP POST request
    req = urllib.request.Request(
        PROFILE_URL,
        data=body,
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "x-rapidapi-host": RAPIDAPI_HOST,
            "x-rapidapi-key": RAPIDAPI_KEY,
        },
    )

    # Execute request and translate HTTP/network failures into InstagramAPIError
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if not data or not data.get("username"):
                raise InstagramAPIError(f"Instagram user '@{clean_user}' not found or profile is private.", 404)
            return data
    except urllib.error.HTTPError as e:
        body_err = e.read().decode("utf-8", errors="replace")
        log.error("RapidAPI Instagram error %s: %s", e.code, body_err)
        raise InstagramAPIError(f"Instagram API error ({e.code}): {body_err}", 502)
    except Exception as e:
        log.error("RapidAPI request failed: %s", e)
        raise InstagramAPIError(f"Could not connect to Instagram service: {e}", 502)


def sync_instagram_to_db(creator_id: int, username: str, db: Session) -> dict:
    """Syncs live Instagram profile into database social_accounts and posts."""
    raw = fetch_instagram_profile(username)

    uname = raw.get("username", username).strip().lstrip("@")
    pk = str(raw.get("pk") or raw.get("id") or uname)
    followers = int(raw.get("follower_count") or 0)
    media_count = int(raw.get("media_count") or 0)
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    # Migration 0005 scopes social_accounts uniqueness per creator, so do not delete other creators' accounts.

    # Find or create Instagram social account
    account = db.scalars(
        select(SocialAccount).where(
            SocialAccount.creator_id == creator_id,
            SocialAccount.platform == "instagram",
        )
    ).first()

    if not account:
        account = SocialAccount(
            creator_id=creator_id,
            platform="instagram",
            username=f"@{uname}",
            platform_user_id=pk,
            followers=followers,
            is_active=True,
            is_live=True,
            total_views=0,  # Basic profile endpoint does not expose real view counts
            video_count=media_count,
            last_synced_at=now,
        )
        db.add(account)
        db.flush()
    else:
        account.username = f"@{uname}"
        account.platform_user_id = pk
        account.followers = followers
        account.video_count = media_count
        account.is_live = True
        account.last_synced_at = now

    # Record genuine daily snapshot in audience_analytics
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

    return {
        "status": "success",
        "message": f"@{uname} profile synced (followers & media count from Instagram; post-level views unavailable on basic endpoint)",
        "platform": "instagram",
        "is_live": True,
        "username": account.username,
        "followers": account.followers,
        "media_count": account.video_count,
    }
