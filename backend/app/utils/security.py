"""Password hashing, JWT tokens and reversible encryption of camera sources.

* Passwords: PBKDF2-HMAC-SHA256 with per-user salt (stdlib only).
* Camera sources (RTSP URLs with credentials): encrypted at rest with Fernet.
* JWT: short-lived bearer tokens for API access, even shorter "stream" tokens
  for MJPEG viewing (an ``<img>`` tag cannot send an Authorization header).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
from datetime import timedelta
from typing import Any, Optional
from urllib.parse import urlsplit

import jwt
from cryptography.fernet import Fernet, InvalidToken

from app.config import Settings
from app.utils.time_utils import utcnow

JWT_ALGORITHM = "HS256"


# ---------------------------------------------------------------- passwords
def hash_password(password: str, iterations: int = 390_000) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), iterations)
    return f"pbkdf2_sha256${iterations}${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt, digest = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iters))
        return hmac.compare_digest(dk.hex(), digest)
    except (ValueError, TypeError):
        return False


# --------------------------------------------------------------------- JWT
def create_token(settings: Settings, subject: str, role: str, *, kind: str = "access",
                 minutes: Optional[int] = None, extra: Optional[dict[str, Any]] = None) -> str:
    now = utcnow()
    payload: dict[str, Any] = {
        "sub": subject,
        "role": role,
        "kind": kind,
        "iat": now,
        "exp": now + timedelta(minutes=minutes if minutes is not None else settings.access_token_minutes),
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.secret_key, algorithm=JWT_ALGORITHM)


def decode_token(settings: Settings, token: str, *, kind: str = "access") -> dict[str, Any]:
    """Decode and validate a token; raises ``jwt.PyJWTError`` on any problem."""
    payload = jwt.decode(token, settings.secret_key, algorithms=[JWT_ALGORITHM])
    if payload.get("kind") != kind:
        raise jwt.InvalidTokenError("wrong token kind")
    return payload


# ------------------------------------------------------- source encryption
def _fernet(settings: Settings) -> Fernet:
    if settings.encryption_key:
        key = settings.encryption_key.encode()
    else:
        key = base64.urlsafe_b64encode(hashlib.sha256(("enc:" + settings.secret_key).encode()).digest())
    return Fernet(key)


def encrypt_secret(settings: Settings, plaintext: str) -> str:
    return _fernet(settings).encrypt(plaintext.encode()).decode()


def decrypt_secret(settings: Settings, token: str) -> str:
    try:
        return _fernet(settings).decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise ValueError("stored camera source cannot be decrypted (SECRET_KEY/ENCRYPTION_KEY changed?)") from exc


NETWORK_SCHEMES = ("rtsp", "rtsps", "rtmp", "rtmps", "http", "https")
_USB_RE = re.compile(r"^(\d{1,2}|/dev/video\d+)$")


def mask_source(source_type: str, source: str) -> str:
    """Human-safe description of a source: never includes credentials, path or query."""
    if source_type == "rtsp":
        try:
            parts = urlsplit(source)
            host = parts.hostname or "unknown-host"
            port = f":{parts.port}" if parts.port else ""
            return f"{parts.scheme}://{host}{port}/***"
        except ValueError:
            return "rtsp://***"
    if source_type == "webcam":
        return f"webcam:{source}"
    return "file"


def validate_source(source_type: str, source: str) -> str:
    """Validate and normalise a source string; raises ``ValueError``."""
    source = (source or "").strip()
    if not source:
        raise ValueError("source must not be empty")
    if source_type == "rtsp":
        parts = urlsplit(source)
        if parts.scheme.lower() not in NETWORK_SCHEMES or not parts.hostname:
            raise ValueError("stream must be a URL like rtsp://host:554/path, rtmp://host/live/cam, "
                             "http://host/video or http://host:8888/cam/index.m3u8")
    elif source_type == "webcam":
        if not _USB_RE.match(source):
            raise ValueError("webcam source must be a device index (e.g. 0) or /dev/videoN")
    else:
        raise ValueError(f"unsupported source_type {source_type!r}")
    return source


def random_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode()
