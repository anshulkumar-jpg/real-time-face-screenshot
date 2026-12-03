from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel


class SnapshotOut(BaseModel):
    """Snapshot metadata. File locations are exposed only as authenticated API URLs, never server paths."""

    id: str
    camera_id: str
    tracking_id: int
    event_type: str
    event_time: datetime            # UTC
    event_time_local: str           # in the configured display timezone
    timezone: str
    face_confidence: float
    yaw: float
    pitch: float
    roll: float
    look_duration_seconds: float
    bbox: dict[str, Any]
    camera_config: dict[str, Any]
    details: dict[str, Any]
    face_url: str
    image_url: str
    annotated_url: Optional[str] = None


class SnapshotList(BaseModel):
    items: list[SnapshotOut]
    total: int
    page: int
    page_size: int
