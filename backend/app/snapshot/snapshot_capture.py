"""Snapshot job construction, naming and metadata."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Optional

import numpy as np

from app.decision_engine.engine import SnapshotDecision
from app.schemas.detection_settings import EffectiveSettings
from app.utils.image_utils import Box
from app.utils.time_utils import to_local, utcnow

EVENT_TYPE_CAMERA_LOOK = "camera_look"


@dataclass
class SnapshotJob:
    event_id: str
    camera_id: str
    event_time: datetime            # UTC
    tracking_id: int
    frame: np.ndarray               # untouched original frame (copy)
    bbox: Box
    face_confidence: float
    yaw: float
    pitch: float
    roll: float
    look_duration: float
    camera_config: dict[str, Any]
    jpeg_quality: int
    face_padding: float
    save_annotated: bool
    facing_label: str = "FACING"
    details: dict[str, Any] = field(default_factory=dict)
    event_type: str = EVENT_TYPE_CAMERA_LOOK
    on_done: Optional[Callable[["SnapshotJob", bool], None]] = None


def build_snapshot_job(frame: np.ndarray, decision: SnapshotDecision, camera_id: str,
                       settings: EffectiveSettings, *, video_time: Optional[float] = None,
                       extra_details: Optional[dict[str, Any]] = None,
                       on_done: Optional[Callable[[SnapshotJob, bool], None]] = None,
                       event_time: Optional[datetime] = None) -> SnapshotJob:
    details: dict[str, Any] = {
        "pose_reliability": round(decision.pose.reliability, 3),
        "pose_source": decision.pose.source,
        "yaw_deviation": None if decision.facing.yaw_deviation is None else round(decision.facing.yaw_deviation, 2),
        "pitch_deviation": None if decision.facing.pitch_deviation is None else round(decision.facing.pitch_deviation, 2),
        "frame_size": [int(frame.shape[1]), int(frame.shape[0])],
    }
    if decision.pose.gaze is not None:
        details["gaze"] = {"horizontal": round(decision.pose.gaze.horizontal, 3),
                           "vertical": round(decision.pose.gaze.vertical, 3)}
    if video_time is not None:
        details["video_time_seconds"] = round(video_time, 3)
    if extra_details:
        details.update(extra_details)
    return SnapshotJob(
        event_id=str(uuid.uuid4()),
        camera_id=camera_id,
        event_time=event_time or utcnow(),
        tracking_id=decision.track_id,
        frame=frame.copy(),  # decouple from the capture buffer; never the annotated frame
        bbox=decision.bbox,
        face_confidence=float(decision.detection.confidence),
        yaw=float(decision.pose.yaw), pitch=float(decision.pose.pitch), roll=float(decision.pose.roll),
        look_duration=float(decision.look_duration),
        camera_config=settings.decision_dict(),
        jpeg_quality=settings.jpeg_quality,
        face_padding=settings.face_padding,
        save_annotated=settings.save_annotated,
        details=details,
        on_done=on_done,
    )


def snapshot_filename(event_time: datetime, event_id: str, kind: str, tz_name: str = "UTC") -> str:
    """``snapshot_<local time>_<short id>_<kind>.jpg`` -- unique because of the event-id part."""
    if kind not in ("face", "original", "annotated"):
        raise ValueError(f"unknown snapshot kind {kind!r}")
    stamp = to_local(event_time, tz_name).strftime("%H%M%S")
    return f"snapshot_{stamp}_{event_id.replace('-', '')[:12]}_{kind}.jpg"


def snapshot_key(camera_id: str, event_time: datetime, event_id: str, kind: str, tz_name: str = "UTC") -> str:
    """Storage key ``<camera_id>/<YYYY-MM-DD>/<filename>``; camera and date are generated dynamically."""
    date_dir = to_local(event_time, tz_name).strftime("%Y-%m-%d")
    return f"{camera_id}/{date_dir}/{snapshot_filename(event_time, event_id, kind, tz_name)}"
