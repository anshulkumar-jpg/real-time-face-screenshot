"""USB / built-in webcam input."""
from __future__ import annotations

import sys

import cv2

from app.camera.base import OpenCVSource


class WebcamStream(OpenCVSource):
    def __init__(self, device: str):
        super().__init__()
        self._device = device

    def _create_capture(self) -> cv2.VideoCapture:
        target = int(self._device) if self._device.isdigit() else self._device
        if sys.platform.startswith("win"):
            return cv2.VideoCapture(target, cv2.CAP_DSHOW)
        if sys.platform.startswith("linux"):
            return cv2.VideoCapture(target, cv2.CAP_V4L2)
        return cv2.VideoCapture(target)
