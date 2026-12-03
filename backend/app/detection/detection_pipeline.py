"""Detection pipeline: face detection followed by head-pose estimation."""
from __future__ import annotations

from typing import Optional

import numpy as np

from app.detection.face_detector import FaceDetector, filter_detections
from app.detection.head_pose_estimator import HeadPoseEstimator
from app.detection.types import FaceDetection, FaceObservation, PoseResult
from app.schemas.detection_settings import EffectiveSettings


class DetectionPipeline:
    """Detect faces, then estimate pose for the eligible ones.

    Pose estimation is the expensive step, so it is limited to faces that pass
    the configured confidence and minimum-size checks and to the
    ``max_pose_faces`` largest of them.  Every other detection is still returned
    (the tracker uses it) with an *uncertain* pose stating why it was skipped.
    """

    def __init__(self, detector: FaceDetector, pose_estimator: Optional[HeadPoseEstimator],
                 max_pose_faces: int = 8):
        self.detector = detector
        self.pose_estimator = pose_estimator
        self.max_pose_faces = max_pose_faces

    def run(self, frame: np.ndarray, settings: EffectiveSettings) -> list[FaceObservation]:
        raw = self.detector.detect(frame)
        all_valid = filter_detections(raw, frame.shape, settings, apply_thresholds=False)
        eligible = filter_detections(all_valid, frame.shape, settings, apply_thresholds=True)
        eligible.sort(key=lambda d: d.area, reverse=True)
        selected = {id(d) for d in eligible[: self.max_pose_faces]}
        eligible_ids = {id(d) for d in eligible}

        out: list[FaceObservation] = []
        for det in all_valid:
            if id(det) in selected and self.pose_estimator is not None:
                pose = self.pose_estimator.estimate(frame, det, settings)
            elif id(det) in eligible_ids:
                pose = PoseResult.uncertain("pose_budget_exceeded")
            elif det.confidence < settings.face_confidence_threshold:
                pose = PoseResult.uncertain("low_face_confidence")
            else:
                pose = PoseResult.uncertain("face_too_small")
            out.append(FaceObservation(detection=det, pose=pose))
        return out

    def close(self) -> None:
        self.detector.close()
        if self.pose_estimator is not None:
            self.pose_estimator.close()
