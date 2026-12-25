"""Symmetric Fernet encryption helpers for OAuth tokens stored at rest."""

import base64
import hashlib
import logging
import os

from cryptography.fernet import Fernet, InvalidToken

from ..config import SECRET_KEY

log = logging.getLogger("creatoriq.crypto")


def _get_fernet() -> Fernet:
    """Return a Fernet instance from TOKEN_ENCRYPTION_KEY or a non-production dev fallback."""
    key = os.getenv("TOKEN_ENCRYPTION_KEY", "").strip()
    if key:
        return Fernet(key.encode("utf-8"))

    is_prod = (
        os.getenv("ENV", "").strip().lower() == "production"
        or os.getenv("VERCEL_ENV", "").strip().lower() == "production"
        or os.getenv("VERCEL", "").strip() == "1"
    )
    if is_prod:
        raise RuntimeError("TOKEN_ENCRYPTION_KEY must be set in production.")

    # Non-production deterministic fallback derived from SECRET_KEY
    digest = hashlib.sha256(SECRET_KEY.encode("utf-8")).digest()
    dev_key = base64.urlsafe_b64encode(digest)
    return Fernet(dev_key)


def encrypt_token(val: str) -> str:
    """Encrypt an OAuth token string for database storage."""
    if not val:
        return val
    return _get_fernet().encrypt(val.encode("utf-8")).decode("utf-8")


def decrypt_token(val: str) -> str:
    """Decrypt an OAuth token, falling back gracefully for legacy plaintext values."""
    if not val:
        return val
    try:
        return _get_fernet().decrypt(val.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        log.warning("OAuth token decryption failed; returning value as legacy plaintext.")
        return val
