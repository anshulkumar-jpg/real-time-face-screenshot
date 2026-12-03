from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import JSON, Boolean, Float, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, UTCDateTime
from app.utils.time_utils import utcnow


def _uuid() -> str:
    return str(uuid.uuid4())


class Camera(Base):
    __tablename__ = "cameras"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)  # rtsp | webcam
    source_encrypted: Mapped[str] = mapped_column(Text, nullable=False)   # Fernet token, never plaintext
    source_display: Mapped[str] = mapped_column(String(255), nullable=False)  # credential-free description
    snapshot_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    desired_running: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow, nullable=False)


class SnapshotEvent(Base):
    __tablename__ = "snapshot_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)  # unique event / snapshot ID
    # Deliberately not a foreign key: evidence must survive camera deletion until retention expires it.
    camera_id: Mapped[str] = mapped_column(String(64), nullable=False)
    tracking_id: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False, default="camera_look")
    event_time: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)  # always UTC
    face_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    yaw: Mapped[float] = mapped_column(Float, nullable=False)
    pitch: Mapped[float] = mapped_column(Float, nullable=False)
    roll: Mapped[float] = mapped_column(Float, nullable=False)
    look_duration_seconds: Mapped[float] = mapped_column(Float, nullable=False)
    face_path: Mapped[str] = mapped_column(String(512), nullable=False)       # storage keys, relative
    original_path: Mapped[str] = mapped_column(String(512), nullable=False)
    annotated_path: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    bbox: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    camera_config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    __table_args__ = (
        Index("ix_snapshot_events_camera_time", "camera_id", "event_time"),
        Index("ix_snapshot_events_event_time", "event_time"),
        Index("ix_snapshot_events_tracking_id", "tracking_id"),
    )


class SystemConfig(Base):
    __tablename__ = "system_config"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow, nullable=False)


class VideoJob(Base):
    __tablename__ = "video_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    camera_id: Mapped[str] = mapped_column(String(64), nullable=False)  # virtual id used for the snapshots
    filename: Mapped[str] = mapped_column(String(255), nullable=False)  # sanitised original name
    stored_path: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)  # internal only
    settings_camera_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    total_frames: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    processed_frames: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    snapshots_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    started_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)

    __table_args__ = (Index("ix_video_jobs_status", "status"),)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="admin")  # admin | viewer
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
