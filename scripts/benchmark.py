#!/usr/bin/env python3
"""Measure real per-frame latency of the detection pipeline on THIS machine.

    python scripts/benchmark.py                       # bundled public-domain test image
    python scripts/benchmark.py --image my.jpg --frames 200
    python scripts/benchmark.py --scale 0.5 1 2       # also test resized inputs

Reports face detection + head pose latency (p50/p95/mean) and the resulting max sustainable analysed FPS
per worker. It never fabricates numbers: whatever it prints was measured by this run.
"""
import argparse
import platform
import statistics
import sys
import time
from pathlib import Path

import _common  # noqa: F401
import cv2
import numpy as np

from app.config import RuntimeDefaults, get_settings
from app.schemas.detection_settings import resolve_settings
from app.workers.frame_processor import FrameProcessor

DEFAULT_IMAGE = _common.BACKEND / "tests" / "data" / "astronaut.jpg"


def pct(values: list[float], p: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", type=Path, default=DEFAULT_IMAGE)
    ap.add_argument("--frames", type=int, default=100)
    ap.add_argument("--warmup", type=int, default=10)
    ap.add_argument("--scale", type=float, nargs="+", default=[1.0])
    args = ap.parse_args()

    img = cv2.imread(str(args.image))
    if img is None:
        print(f"cannot read image {args.image}", file=sys.stderr)
        return 1
    settings = get_settings()
    eff = resolve_settings(RuntimeDefaults.from_settings(settings), None)
    proc = FrameProcessor.from_settings(settings)
    print(f"python {platform.python_version()} | {platform.machine()} | cpus={__import__('os').cpu_count()} "
          f"| cv2 {cv2.__version__} | detector={settings.face_detector_backend} | GPU_DEVICE={settings.gpu_device}")
    try:
        for scale in args.scale:
            frame = img if scale == 1.0 else cv2.resize(img, None, fx=scale, fy=scale)
            h, w = frame.shape[:2]
            faces = 0
            for _ in range(args.warmup):
                faces = len(proc.pipeline.run(frame, eff))
            lat = []
            for _ in range(args.frames):
                t = time.perf_counter()
                faces = len(proc.pipeline.run(frame, eff))
                lat.append((time.perf_counter() - t) * 1000)
            mean = statistics.fmean(lat)
            print(f"{w}x{h}: faces={faces} frames={len(lat)}  p50={pct(lat, 50):.1f} ms  p95={pct(lat, 95):.1f} ms  "
                  f"mean={mean:.1f} ms  => ~{1000 / mean:.0f} analysed fps/worker (single thread)")
    finally:
        proc.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
