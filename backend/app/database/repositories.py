"""Thin repository layer. Each repository wraps a single SQLAlchemy ``Session``."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Optional, Sequence

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.database.models import Camera, SnapshotEvent, SystemConfig, User, VideoJob


class CameraRepository:
    def __init__(self, db: Session):
        self.db = db

    def get(self, camera_id: str) -> Optional[Camera]:
        return self.db.get(Camera, camera_id)

    def list(self) -> Sequence[Camera]:
        return self.db.scalars(select(Camera).order_by(Camera.created_at, Camera.id)).all()

    def count(self) -> int:
        return self.db.scalar(select(func.count()).select_from(Camera)) or 0

    def next_id(self) -> str:
        used = {m for (cid,) in self.db.execute(select(Camera.id)) if (m := re.fullmatch(r"camera_(\d+)", cid))}
        nums = {int(m.group(1)) for m in used}
        n = 1
        while n in nums:
            n += 1
        return f"camera_{n:02d}"

    def add(self, camera: Camera) -> Camera:
        self.db.add(camera)
        self.db.flush()
        return camera

    def delete(self, camera: Camera) -> None:
        self.db.delete(camera)
        self.db.flush()


class SnapshotRepository:
    def __init__(self, db: Session):
        self.db = db

    def add(self, event: SnapshotEvent) -> SnapshotEvent:
        self.db.add(event)
        self.db.flush()
        return event

    def get(self, snapshot_id: str) -> Optional[SnapshotEvent]:
        return self.db.get(SnapshotEvent, snapshot_id)

    def _filtered(self, stmt, camera_id, start, end, tracking_id):
        if camera_id:
            stmt = stmt.where(SnapshotEvent.camera_id == camera_id)
        if start:
            stmt = stmt.where(SnapshotEvent.event_time >= start)
        if end:
            stmt = stmt.where(SnapshotEvent.event_time <= end)
        if tracking_id is not None:
            stmt = stmt.where(SnapshotEvent.tracking_id == tracking_id)
        return stmt

    def list(self, *, camera_id: Optional[str] = None, start: Optional[datetime] = None,
             end: Optional[datetime] = None, tracking_id: Optional[int] = None,
             offset: int = 0, limit: int = 24) -> tuple[Sequence[SnapshotEvent], int]:
        base = self._filtered(select(SnapshotEvent), camera_id, start, end, tracking_id)
        total = self.db.scalar(
            self._filtered(select(func.count()).select_from(SnapshotEvent), camera_id, start, end, tracking_id)
        ) or 0
        rows = self.db.scalars(
            base.order_by(SnapshotEvent.event_time.desc(), SnapshotEvent.id).offset(offset).limit(limit)
        ).all()
        return rows, total

    def count(self, camera_id: Optional[str] = None) -> int:
        stmt = select(func.count()).select_from(SnapshotEvent)
        if camera_id:
            stmt = stmt.where(SnapshotEvent.camera_id == camera_id)
        return self.db.scalar(stmt) or 0

    def recent(self, limit: int = 8) -> Sequence[SnapshotEvent]:
        return self.db.scalars(select(SnapshotEvent).order_by(SnapshotEvent.event_time.desc()).limit(limit)).all()

    def delete(self, event: SnapshotEvent) -> None:
        self.db.delete(event)
        self.db.flush()

    def expired(self, cutoff: datetime, limit: int = 500) -> Sequence[SnapshotEvent]:
        return self.db.scalars(
            select(SnapshotEvent).where(SnapshotEvent.event_time < cutoff)
            .order_by(SnapshotEvent.event_time).limit(limit)
        ).all()


class ConfigRepository:
    def __init__(self, db: Session):
        self.db = db

    def all(self) -> dict[str, Any]:
        return {r.key: r.value for r in self.db.scalars(select(SystemConfig))}

    def set_many(self, values: dict[str, Any]) -> None:
        for key, value in values.items():
            row = self.db.get(SystemConfig, key)
            if row is None:
                self.db.add(SystemConfig(key=key, value=value))
            else:
                row.value = value
        self.db.flush()

    def clear(self) -> None:
        self.db.execute(delete(SystemConfig))


class VideoJobRepository:
    def __init__(self, db: Session):
        self.db = db

    def add(self, job: VideoJob) -> VideoJob:
        self.db.add(job)
        self.db.flush()
        return job

    def get(self, job_id: str) -> Optional[VideoJob]:
        return self.db.get(VideoJob, job_id)

    def list(self, limit: int = 50) -> Sequence[VideoJob]:
        return self.db.scalars(select(VideoJob).order_by(VideoJob.created_at.desc()).limit(limit)).all()

    def active(self) -> Sequence[VideoJob]:
        return self.db.scalars(select(VideoJob).where(VideoJob.status.in_(("queued", "running")))).all()


class UserRepository:
    def __init__(self, db: Session):
        self.db = db

    def get_by_username(self, username: str) -> Optional[User]:
        return self.db.scalar(select(User).where(User.username == username))

    def count(self) -> int:
        return self.db.scalar(select(func.count()).select_from(User)) or 0

    def add(self, user: User) -> User:
        self.db.add(user)
        self.db.flush()
        return user
