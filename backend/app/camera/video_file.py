"""Uploaded video file input (read as fast as the pipeline can consume)."""
from __future__ import annotations

from pathlib import Path

import cv2

from app.camera.base import OpenCVSource


class VideoFileStream(OpenCVSource):
    def __init__(self, path: Path):
        super().__init__()
        self._path = str(path)
        self.frame_count = 0

    def _create_capture(self) -> cv2.VideoCapture:
        return cv2.VideoCapture(self._path, cv2.CAP_FFMPEG)

    def open(self) -> bool:
        ok = super().open()
        if ok and self._cap is not None:
            self.frame_count = int(self._cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            if self.fps <= 0 or self.fps > 240:
                self.fps = 25.0  # container did not report a usable frame rate
        return ok

    def skip(self) -> bool:
        """Advance one frame without decoding it fully (``grab``)."""
        if self._cap is None:
            return False
        try:
            return bool(self._cap.grab())
        except Exception:
            return False
