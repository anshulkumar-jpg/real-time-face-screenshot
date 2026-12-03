import cv2
import numpy as np
import pytest

from app.detection.face_detector import (create_face_detector, filter_detections)
from app.detection.types import FaceDetection
from conftest import MODELS, needs_models
from helpers import astronaut, blank, settings


def test_filter_rejects_invalid_boxes_and_values():
    s = settings()
    dets = [
        FaceDetection((10, 10, 10, 50), 0.9),               # zero width
        FaceDetection((10, 10, 100, 5), 0.9),               # negative height
        FaceDetection((10, 10, 100, 100), float("nan")),    # NaN confidence
        FaceDetection((10, 10, 100, 100), 1.5),             # confidence out of range
        FaceDetection((50, 50, 150, 150), 0.9),             # valid
    ]
    out = filter_detections(dets, (480, 640, 3), s)
    assert [d.bbox for d in out] == [(50, 50, 150, 150)]


def test_filter_applies_confidence_and_min_size():
    s = settings(face_confidence_threshold=0.6, min_face_size_px=48)
    dets = [FaceDetection((0, 0, 100, 100), 0.59), FaceDetection((0, 0, 100, 100), 0.61),
            FaceDetection((0, 0, 40, 100), 0.9)]
    out = filter_detections(dets, (480, 640, 3), s)
    assert len(out) == 1 and out[0].confidence == 0.61
    # thresholds can be skipped (tracker wants low-confidence boxes too)
    assert len(filter_detections(dets, (480, 640, 3), s, apply_thresholds=False)) == 3


def test_filter_drops_faces_mostly_outside_frame():
    s = settings()
    inside = FaceDetection((570, 100, 670, 200), 0.9)    # 70% visible in a 640 wide frame -> kept
    outside = FaceDetection((620, 100, 760, 240), 0.9)   # ~14% visible -> dropped
    out = filter_detections([inside, outside], (480, 640, 3), s, apply_thresholds=False)
    assert out == [inside]


@needs_models
@pytest.mark.parametrize("backend", ["yunet", "mediapipe"])
def test_detector_finds_face_with_valid_output(backend):
    det = create_face_detector(backend, MODELS)
    img = astronaut()
    faces = det.detect(img)
    assert len(faces) == 1
    f = faces[0]
    h, w = img.shape[:2]
    assert 0.6 <= f.confidence <= 1.0
    x1, y1, x2, y2 = f.bbox
    assert 0 <= x1 < x2 <= w and 0 <= y1 < y2 <= h
    det.close()


@needs_models
def test_detector_no_face_in_blank_frame():
    det = create_face_detector("yunet", MODELS)
    assert filter_detections(det.detect(blank()), (480, 640, 3), settings()) == []


@needs_models
def test_detector_handles_multiple_faces_and_scales():
    """Side-by-side copies at two different sizes: both found, different box sizes."""
    img = astronaut()
    small = cv2.resize(img, (300, 300))
    canvas = np.full((520, 900, 3), 30, np.uint8)
    canvas[0:512, 0:512] = img
    canvas[100:400, 560:860] = small
    det = create_face_detector("yunet", MODELS)
    faces = sorted(filter_detections(det.detect(canvas), canvas.shape, settings(min_face_size_px=30)),
                   key=lambda f: f.bbox[0])
    assert len(faces) == 2
    assert faces[0].width > faces[1].width * 1.3
