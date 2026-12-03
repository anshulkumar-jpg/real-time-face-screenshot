"""Network video input: RTSP, RTMP, HLS (.m3u8), MJPEG / HTTP (OpenCV + FFmpeg; optional GStreamer for RTSP)."""
from __future__ import annotations

import os

import cv2

from app.camera.base import OpenCVSource
from app.camera.stream_url import candidates
from app.utils.logger import get_logger

log = get_logger(__name__)

# TCP transport is far more reliable than UDP across NAT/Wi-Fi; `timeout` is in microseconds.
# Must be set before the first VideoCapture is created in the process. FFmpeg ignores the
# rtsp-only option for RTMP/HTTP/HLS inputs.
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|timeout;5000000")

OPEN_TIMEOUT_MS = 8000
READ_TIMEOUT_MS = 8000


def gstreamer_available() -> bool:
    try:
        info = cv2.getBuildInformation()
        return any("GStreamer" in line and "YES" in line for line in info.splitlines())
    except Exception:
        return False


def build_gstreamer_pipeline(url: str, latency_ms: int = 100) -> str:
    return (f'rtspsrc location="{url}" latency={latency_ms} protocols=tcp ! decodebin ! '
            f"videoconvert ! video/x-raw,format=BGR ! appsink drop=true max-buffers=1 sync=false")


class RtspStream(OpenCVSource):
    """Any network stream. Kept under its historical name; the source_type stays ``rtsp``."""

    def __init__(self, url: str, backend: str = "ffmpeg"):
        super().__init__()
        self._urls = candidates(url)  # never logged (may contain credentials)
        self._backend = backend

    def _open_one(self, url: str) -> cv2.VideoCapture:
        if self._backend == "gstreamer" and url.lower().startswith("rtsp"):
            if gstreamer_available():
                return cv2.VideoCapture(build_gstreamer_pipeline(url), cv2.CAP_GSTREAMER)
            log.warning("RTSP_BACKEND=gstreamer requested but OpenCV has no GStreamer support; using FFmpeg")
        return cv2.VideoCapture(
            url, cv2.CAP_FFMPEG,
            [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, OPEN_TIMEOUT_MS, cv2.CAP_PROP_READ_TIMEOUT_MSEC, READ_TIMEOUT_MS])

    def _create_capture(self) -> cv2.VideoCapture:
        last = None
        for i, url in enumerate(self._urls):
            cap = self._open_one(url)
            if cap is not None and cap.isOpened():
                if i:  # a derived address worked (e.g. WebRTC page -> HLS): try it first next time
                    self._urls.insert(0, self._urls.pop(i))
                    log.info("stream opened via alternative address #%d", i)
                return cap
            if cap is not None:
                cap.release()
            last = cap
        return last if last is not None else cv2.VideoCapture()
