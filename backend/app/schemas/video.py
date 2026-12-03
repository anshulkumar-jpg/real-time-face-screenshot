from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class VideoJobOut(BaseModel):
    id: str
    camera_id: str          # virtual camera id under which this job's snapshots are stored
    filename: str
    settings_camera_id: Optional[str] = None
    status: str             # queued | running | completed | failed | stopped
    total_frames: int
    processed_frames: int
    progress: float         # 0..1 (0 if the container does not report a frame count)
    snapshots_count: int
    error: Optional[str] = None
    created_at: datetime
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
