"""Logging setup with credential redaction.

RTSP URLs commonly embed ``user:password@``.  The filter below scrubs any
``scheme://user:pass@host`` pattern from every log record so credentials never
reach log files, even if a library logs a URL.
"""
from __future__ import annotations

import logging
import re
import sys

_CRED_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.\-]*://)[^/\s:@]+(?::[^/\s@]*)?@")
_URL_RE = re.compile(r"\b(rtsps?|rtmp|http|https)://[^\s'\"<>]+", re.IGNORECASE)


def redact(text: str) -> str:
    """Remove credentials from URLs inside ``text``."""
    return _CRED_RE.sub(r"\1***:***@", text)


def sanitize_error(text: str) -> str:
    """Strip full stream URLs (which may reveal host/credentials) from error text."""
    text = redact(text)
    return _URL_RE.sub(lambda m: f"{m.group(1).lower()}://<redacted>", text)


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # pragma: no cover - defensive
            return True
        red = redact(msg)
        if red != msg:
            record.msg = red
            record.args = ()
        return True


_configured = False


def configure_logging(level: int = logging.INFO) -> None:
    global _configured
    if _configured:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    handler.addFilter(RedactingFilter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    for noisy in ("uvicorn.access",):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    _configured = True


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
