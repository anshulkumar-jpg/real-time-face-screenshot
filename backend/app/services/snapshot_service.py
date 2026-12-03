from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.database.models import SnapshotEvent
from app.database.repositories import SnapshotRepository
from app.dependencies import AppContext
from app.schemas.snapshot import SnapshotList, SnapshotOut
from app.storage.file_storage import StorageError
from app.utils.logger import get_logger
from app.utils.time_utils import ensure_utc, to_local

log = get_logger(__name__)
_API = "/api/v1/snapshots"


def to_out(ctx: AppContext, ev: SnapshotEvent) -> SnapshotOut:
    tz = ctx.settings.display_timezone
    return SnapshotOut(
        id=ev.id, camera_id=ev.camera_id, tracking_id=ev.tracking_id, event_type=ev.event_type,
        event_time=ev.event_time, event_time_local=to_local(ev.event_time, tz).isoformat(), timezone=tz,
        face_confidence=ev.face_confidence, yaw=ev.yaw, pitch=ev.pitch, roll=ev.roll,
        look_duration_seconds=ev.look_duration_seconds, bbox=ev.bbox, camera_config=ev.camera_config,
        details=ev.details, face_url=f"{_API}/{ev.id}/face", image_url=f"{_API}/{ev.id}/image",
        annotated_url=f"{_API}/{ev.id}/annotated" if ev.annotated_path else None)


def list_snapshots(ctx: AppContext, db: Session, *, camera_id: Optional[str], start: Optional[datetime],
                   end: Optional[datetime], tracking_id: Optional[int], page: int, page_size: int) -> SnapshotList:
    rows, total = SnapshotRepository(db).list(
        camera_id=camera_id, start=ensure_utc(start) if start else None, end=ensure_utc(end) if end else None,
        tracking_id=tracking_id, offset=(page - 1) * page_size, limit=page_size)
    return SnapshotList(items=[to_out(ctx, r) for r in rows], total=total, page=page, page_size=page_size)


def get_or_404(db: Session, snapshot_id: str) -> SnapshotEvent:
    ev = SnapshotRepository(db).get(snapshot_id)
    if ev is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Snapshot not found")
    return ev


def read_image(ctx: AppContext, ev: SnapshotEvent, kind: str) -> bytes:
    key = {"original": ev.original_path, "face": ev.face_path, "annotated": ev.annotated_path}[kind]
    if not key:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No {kind} image stored for this snapshot")
    try:
        return ctx.storage.read(key)
    except StorageError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Image file is no longer available") from None


def delete_snapshot(ctx: AppContext, db: Session, ev: SnapshotEvent) -> None:
    if ev.id in ctx.writer.in_flight_ids():
        raise HTTPException(status.HTTP_409_CONFLICT, "Snapshot is still being processed")
    for key in (ev.face_path, ev.original_path, ev.annotated_path):
        if key:
            try:
                ctx.storage.delete(key)
            except StorageError as exc:
                raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR,
                                    "Could not delete image files; snapshot kept") from exc
    SnapshotRepository(db).delete(ev)
