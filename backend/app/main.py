"""FastAPI application factory and lifecycle."""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Callable, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.router import api_router
from app.camera.camera_manager import CameraManager
from app.config import Settings, get_settings
from app.database.connection import create_all, make_engine, make_session_factory, session_scope
from app.database.models import User
from app.database.repositories import CameraRepository, UserRepository
from app.dependencies import AppContext
from app.detection.face_detector import _select_dnn_target
from app.schemas.detection_settings import CameraSettings
from app.services.runtime_config import RuntimeConfigService
from app.snapshot.snapshot_writer import SnapshotWriter
from app.storage.file_storage import build_storage
from app.storage.retention_manager import RetentionManager
from app.utils.logger import configure_logging, get_logger
from app.utils.security import hash_password
from app.workers.frame_processor import FrameProcessor
from app.workers.video_job_runner import VideoJobRunner

log = get_logger(__name__)


def _bootstrap_admin(ctx: AppContext) -> None:
    s = ctx.settings
    with session_scope(ctx.session_factory) as db:
        repo = UserRepository(db)
        if repo.count() > 0:
            return
        if not s.admin_password:
            log.warning("No users exist and ADMIN_PASSWORD is not set. Create one with: "
                        "python scripts/create_user.py <username>")
            return
        repo.add(User(username=s.admin_username, role="admin",
                      password_hash=hash_password(s.admin_password, s.password_hash_iterations)))
        log.info("Created initial administrator '%s'", s.admin_username)


def build_context(settings: Settings, *, stream_factory: Optional[Callable] = None,
                  processor_factory: Optional[Callable[[], FrameProcessor]] = None) -> AppContext:
    engine = make_engine(settings.database_url)
    if settings.database_url.startswith("sqlite") or settings.auto_create_tables:
        create_all(engine)
    sf = make_session_factory(engine)
    runtime = RuntimeConfigService(settings, sf)
    runtime.load()
    storage = build_storage(settings.snapshot_storage_path)
    writer = SnapshotWriter(storage, sf, settings.display_timezone, settings.snapshot_writer_threads,
                            settings.snapshot_queue_size)
    manager = CameraManager(settings, runtime.resolve, writer, stream_factory=stream_factory,
                            processor_factory=processor_factory)
    runner = VideoJobRunner(settings, sf, runtime.resolve, writer, processor_factory)
    retention = RetentionManager(storage, sf, lambda: runtime.get().image_retention_days,
                                 writer.in_flight_ids, settings.retention_interval_seconds)
    return AppContext(settings=settings, engine=engine, session_factory=sf, runtime_config=runtime,
                      storage=storage, writer=writer, camera_manager=manager, video_runner=runner,
                      retention=retention, stream_factory=stream_factory,
                      detector_device=_select_dnn_target(settings.gpu_device)[2]
                      if settings.face_detector_backend == "yunet" else "cpu")


def create_app(settings: Optional[Settings] = None, *, stream_factory: Optional[Callable] = None,
               processor_factory: Optional[Callable[[], FrameProcessor]] = None,
               run_background: bool = True) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configure_logging()
        settings.validate_for_runtime()
        ctx = build_context(settings, stream_factory=stream_factory, processor_factory=processor_factory)
        app.state.ctx = ctx
        _bootstrap_admin(ctx)
        ctx.writer.start()
        ctx.video_runner.recover_interrupted()
        if run_background:
            ctx.retention.start()
            try:  # restart cameras that were running before the last shutdown
                from app.services.camera_service import build_spec
                with session_scope(ctx.session_factory) as db:
                    for cam in CameraRepository(db).list():
                        if cam.desired_running:
                            try:
                                ctx.camera_manager.start(build_spec(ctx, cam))
                            except Exception as exc:
                                log.error("could not auto-start camera %s: %s", cam.id, exc)
            except Exception:
                log.exception("camera auto-start failed")
        log.info("application ready (detector device: %s)", ctx.detector_device)
        try:
            yield
        finally:
            log.info("shutting down")
            ctx.camera_manager.stop_all()
            ctx.video_runner.shutdown()
            ctx.retention.stop()
            ctx.writer.stop(drain_timeout=15)
            ctx.engine.dispose()

    app = FastAPI(title="CCTV Camera Look Detection", version="1.0.0", lifespan=lifespan,
                  description="Detects people looking toward a camera and captures snapshots.")
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_credentials=False,
                       allow_methods=["*"], allow_headers=["*"])

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(_: Request, exc: RequestValidationError):
        # Default FastAPI echoes the offending *input*, which could contain an RTSP URL with credentials.
        errors = [{"loc": list(e.get("loc", [])), "msg": e.get("msg", ""), "type": e.get("type", "")}
                  for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": errors})

    @app.get("/health", tags=["system"])
    def health(request: Request):
        ctx: AppContext = request.app.state.ctx
        try:
            with ctx.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            db_ok = True
        except Exception:
            db_ok = False
        return {"status": "ok" if db_ok else "degraded", "database": db_ok}

    app.include_router(api_router)
    return app


_app: Optional[FastAPI] = None


def get_app() -> FastAPI:
    global _app
    if _app is None:
        _app = create_app()
    return _app


def __getattr__(name: str):  # lets `uvicorn app.main:app` work without creating the app at import time
    if name == "app":
        return get_app()
    raise AttributeError(name)
