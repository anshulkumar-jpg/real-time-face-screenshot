from __future__ import annotations

import os

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database.repositories import CameraRepository, SnapshotRepository
from app.dependencies import AppContext, CurrentUser, get_ctx, get_current_user, get_db

router = APIRouter(tags=["system"])


@router.get("/stats")
def stats(ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db),
          _: CurrentUser = Depends(get_current_user)):
    """Numbers for the dashboard overview."""
    from app.services import snapshot_service
    cams = CameraRepository(db).list()
    statuses = ctx.camera_manager.all_status()
    active = sum(1 for c in cams if statuses.get(c.id, {}).get("state") in ("running", "starting", "reconnecting"))
    snaps = SnapshotRepository(db)
    return {
        "total_cameras": len(cams),
        "active_cameras": active,
        "total_snapshots": snaps.count(),
        "recent_snapshots": [snapshot_service.to_out(ctx, e).model_dump(mode="json") for e in snaps.recent(8)],
        "camera_states": {c.id: statuses.get(c.id, {}).get("state", "stopped") for c in cams},
    }


@router.get("/metrics")
def metrics(ctx: AppContext = Depends(get_ctx), _: CurrentUser = Depends(get_current_user)):
    """Processing metrics per camera plus snapshot-writer and process counters."""
    return {
        "cameras": ctx.camera_manager.all_status(),
        "snapshot_writer": ctx.writer.metrics(),
        "running_cameras": ctx.camera_manager.running_count(),
        "max_cameras": ctx.settings.max_cameras,
        "cpu_count": os.cpu_count(),
        "detector_device": ctx.detector_device,
    }
