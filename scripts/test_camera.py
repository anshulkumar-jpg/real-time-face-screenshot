#!/usr/bin/env python3
"""Try a video source with the real pipeline and print what the system sees.

Use it to check connectivity and to *tune the yaw/pitch thresholds on your own footage*:
nothing is saved to the database or snapshot storage.

    python scripts/test_camera.py --type webcam --source 0
    python scripts/test_camera.py --type rtsp --source "rtsp://user:pass@192.168.1.20:554/stream1"
    python scripts/test_camera.py --type file --source sample.mp4 --seconds 20 --save-debug debug.jpg
"""
import argparse
import sys
import time
from pathlib import Path

import _common  # noqa: F401
import cv2

from app.camera.camera_worker import CameraSpec
from app.camera.camera_manager import make_stream
from app.camera.video_file import VideoFileStream
from app.config import RuntimeDefaults, get_settings
from app.schemas.detection_settings import CameraSettings, resolve_settings
from app.utils.image_utils import draw_face_annotation, is_valid_frame
from app.utils.logger import redact
from app.workers.frame_processor import FrameProcessor


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--type", choices=["rtsp", "webcam", "file"], required=True)
    ap.add_argument("--source", required=True)
    ap.add_argument("--seconds", type=float, default=10.0, help="how long to run")
    ap.add_argument("--yaw-offset", type=float, default=0.0)
    ap.add_argument("--pitch-offset", type=float, default=0.0)
    ap.add_argument("--save-debug", help="write the last annotated frame to this JPEG")
    args = ap.parse_args()

    settings = get_settings()
    eff = resolve_settings(RuntimeDefaults.from_settings(settings),
                           CameraSettings(yaw_offset=args.yaw_offset, pitch_offset=args.pitch_offset))
    stream = VideoFileStream(Path(args.source)) if args.type == "file" else make_stream(
        CameraSpec(id="test", name="test", source_type=args.type, source=args.source), settings.rtsp_backend)
    if not stream.open():
        print("FAILED: could not open the source (check address/credentials/device).")
        return 1
    print(f"Connected: {stream.width}x{stream.height} @ {stream.fps:.1f} fps")
    processor = FrameProcessor.from_settings(settings)
    start = time.monotonic()
    n = 0
    last_print = 0.0
    last_img = None
    idx = 0
    try:
        while time.monotonic() - start < args.seconds:
            ok, frame = stream.read()
            if not ok or not is_valid_frame(frame):
                if args.type == "file":
                    break
                continue
            ts = idx / stream.fps if args.type == "file" and stream.fps else time.monotonic() - start
            idx += 1
            res = processor.process(frame, ts, eff)
            n += 1
            img = frame.copy()
            for ev in res.evaluations:
                draw_face_annotation(img, ev.bbox, [f"ID {ev.track_id} {ev.facing.state.value}",
                                                    f"Y{ev.pose.yaw:+.0f} P{ev.pose.pitch:+.0f}"])
            last_img = img
            if time.monotonic() - last_print > 1.0:
                last_print = time.monotonic()
                for ev in res.evaluations:
                    print(f"t={ts:6.2f}s track {ev.track_id}: {ev.facing.state.value:10s} "
                          f"yaw {ev.pose.yaw:+6.1f} pitch {ev.pose.pitch:+6.1f} roll {ev.pose.roll:+6.1f} "
                          f"conf {ev.detection.confidence:.2f} reliability {ev.pose.reliability:.2f} "
                          f"look {ev.look_duration:.2f}s {','.join(ev.facing.reasons)}")
                if not res.evaluations:
                    print(f"t={ts:6.2f}s no tracked faces ({res.faces_detected} raw detections)")
    finally:
        stream.release()
        processor.close()
    el = max(1e-6, time.monotonic() - start)
    print(f"Processed {n} frames in {el:.1f}s ({n / el:.1f} fps) from {redact(args.source)[:60]}")
    if args.save_debug and last_img is not None:
        cv2.imwrite(args.save_debug, last_img)
        print(f"Saved {args.save_debug}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
