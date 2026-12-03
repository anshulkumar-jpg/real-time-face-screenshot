from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Optional

from fastapi import HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.camera.video_file import VideoFileStream
from app.database.models import VideoJob
from app.database.repositories import CameraRepository, VideoJobRepository
from app.dependencies import AppContext
from app.schemas.video import VideoJobOut
from app.utils.logger import get_logger

log = get_logger(__name__)
ALLOWED_EXT = {".mp4", ".avi", ".mov", ".mkv", ".webm", ".m4v"}
_CHUNK = 1024 * 1024


def to_out(job: VideoJob) -> VideoJobOut:
    progress = 0.0
    if job.status == "completed":
        progress = 1.0
    elif job.total_frames > 0:
        progress = min(1.0, job.processed_frames / job.total_frames)
    return VideoJobOut(
        id=job.id, camera_id=job.camera_id, filename=job.filename, settings_camera_id=job.settings_camera_id,
        status=job.status, total_frames=job.total_frames, processed_frames=job.processed_frames,
        progress=round(progress, 4), snapshots_count=job.snapshots_count, error=job.error,
        created_at=job.created_at, started_at=job.started_at, finished_at=job.finished_at)


def _clean_name(name: str) -> str:
    base = Path(name or "video").name
    return re.sub(r"[^A-Za-z0-9._ -]", "_", base)[:200] or "video"


async def create_job_from_upload(ctx: AppContext, db: Session, file: UploadFile,
                                 settings_camera_id: Optional[str]) -> VideoJob:
    name = _clean_name(file.filename or "video")
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                            f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXT))}")
    if settings_camera_id and CameraRepository(db).get(settings_camera_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Camera '{settings_camera_id}' not found")

    job_id = str(uuid.uuid4())
    dest_dir = ctx.settings.upload_storage_path
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{job_id}{ext}"  # server-generated name; the client name is never used as a path
    limit = ctx.settings.max_upload_mb * 1024 * 1024
    size = 0
    try:
        with open(dest, "wb") as fh:
            while chunk := await file.read(_CHUNK):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413,
                                        f"File exceeds the {ctx.settings.max_upload_mb} MB upload limit")
                fh.write(chunk)
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise
    except OSError as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(status.HTTP_507_INSUFFICIENT_STORAGE, "Could not store the uploaded file") from exc

    probe = VideoFileStream(dest)
    try:
        ok = probe.open()
        ok_frame = ok and probe.read()[0]
    finally:
        probe.release()
    if not ok_frame:
        dest.unlink(missing_ok=True)
        raise HTTPException(422, "The file is not a readable video")

    job = VideoJob(id=job_id, camera_id=f"upload_{job_id[:8]}", filename=name, stored_path=str(dest),
                   settings_camera_id=settings_camera_id, status="queued", total_frames=probe.frame_count)
    VideoJobRepository(db).add(job)
    return job
