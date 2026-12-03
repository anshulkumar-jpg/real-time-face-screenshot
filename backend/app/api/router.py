from fastapi import APIRouter

from app.api.v1 import auth, cameras, config, snapshots, streams, system, video

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(cameras.router)
api_router.include_router(streams.router)
api_router.include_router(snapshots.router)
api_router.include_router(video.router)
api_router.include_router(config.router)
api_router.include_router(system.router)
