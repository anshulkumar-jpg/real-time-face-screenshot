#!/usr/bin/env python3
"""Report what GPU acceleration is actually available to this application.

    python scripts/check_gpu.py
"""
import shutil
import subprocess

import _common  # noqa: F401


def main() -> None:
    print("== NVIDIA driver ==")
    if shutil.which("nvidia-smi"):
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"],
                             capture_output=True, text=True)
        print(out.stdout.strip() or out.stderr.strip())
    else:
        print("nvidia-smi not found: no NVIDIA driver visible in this environment")

    import cv2
    print("\n== OpenCV ==")
    print("version:", cv2.__version__)
    try:
        n = cv2.cuda.getCudaEnabledDeviceCount()
    except Exception:
        n = 0
    print("CUDA devices usable by OpenCV DNN:", n)
    if n == 0:
        print("-> YuNet face detection runs on CPU. (Standard `pip` OpenCV wheels have no CUDA.)")

    print("\n== ONNX Runtime (informational; not used by the default pipeline) ==")
    try:
        import onnxruntime as ort
        print("providers:", ort.get_available_providers())
    except ImportError:
        print("onnxruntime not installed")

    print("\n== MediaPipe ==")
    try:
        import mediapipe
        print("version:", mediapipe.__version__, "(Face Landmarker runs on CPU/XNNPACK in the Python wheels)")
    except ImportError:
        print("mediapipe not installed")

    from app.config import get_settings
    from app.detection.face_detector import _select_dnn_target
    s = get_settings()
    print(f"\nGPU_DEVICE={s.gpu_device!r} -> face detector device: {_select_dnn_target(s.gpu_device)[2]}")


if __name__ == "__main__":
    main()
