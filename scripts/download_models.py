#!/usr/bin/env python3
"""Download the pretrained models into ./models (idempotent).

    python scripts/download_models.py            # required models
    python scripts/download_models.py --force    # re-download everything
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "models"

# (relative path, url, minimum size in bytes, optional sha256)
FILES = [
    ("face_detection/face_detection_yunet_2023mar.onnx",
     "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/"
     "face_detection_yunet_2023mar.onnx",
     200_000, "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"),
    ("head_pose/face_landmarker.task",
     "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
     3_000_000, None),
    ("face_detection/blaze_face_short_range.tflite",  # only needed for FACE_DETECTOR_BACKEND=mediapipe
     "https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/1/"
     "blaze_face_short_range.tflite",
     100_000, None),
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def valid(path: Path, min_size: int, digest: str | None) -> bool:
    if not path.is_file() or path.stat().st_size < min_size:
        return False
    return digest is None or sha256(path) == digest


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="download again even if the file exists")
    args = ap.parse_args()
    failed = 0
    for rel, url, min_size, digest in FILES:
        dest = MODELS / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not args.force and valid(dest, min_size, digest):
            print(f"[ok]   {rel} (already present)")
            continue
        print(f"[get]  {rel} ...", end=" ", flush=True)
        try:
            tmp = dest.with_suffix(dest.suffix + ".part")
            urllib.request.urlretrieve(url, tmp)
            if not valid(tmp, min_size, digest):
                raise RuntimeError("downloaded file failed size/checksum validation")
            tmp.replace(dest)
            print(f"done ({dest.stat().st_size / 1e6:.1f} MB)")
        except Exception as exc:
            failed += 1
            print(f"FAILED: {exc}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
