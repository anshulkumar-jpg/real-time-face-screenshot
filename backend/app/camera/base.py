"""Frame-source abstraction shared by RTSP, webcam and video-file inputs."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional

import cv2
import numpy as np


class FrameSource(ABC):
    """A readable video source. ``read`` never raises; failures are reported by ``ok=False``."""

    fps: float = 0.0
    width: int = 0
    height: int = 0

    @abstractmethod
    def open(self) -> bool: ...

    @abstractmethod
    def read(self) -> tuple[bool, Optional[np.ndarray]]: ...

    @abstractmethod
    def release(self) -> None: ...


class OpenCVSource(FrameSource):
    """Shared behaviour for sources backed by ``cv2.VideoCapture``."""

    def __init__(self) -> None:
        self._cap: Optional[cv2.VideoCapture] = None

    @abstractmethod
    def _create_capture(self) -> cv2.VideoCapture: ...

    def open(self) -> bool:
        self.release()
        try:
            cap = self._create_capture()
        except Exception:
            return False
        if cap is None or not cap.isOpened():
            if cap is not None:
                cap.release()
            return False
        try:
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # keep latency low; ignored by some backends
        except Exception:
            pass
        self._cap = cap
        self.fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        self.width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        self.height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        return True

    def read(self) -> tuple[bool, Optional[np.ndarray]]:
        if self._cap is None:
            return False, None
        try:
            ok, frame = self._cap.read()
        except Exception:
            return False, None
        return bool(ok), frame if ok else None

    def release(self) -> None:
        cap, self._cap = self._cap, None
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass
