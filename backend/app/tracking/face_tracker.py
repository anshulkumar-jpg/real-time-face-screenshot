"""ByteTrack-style multi-face tracker.

Association is two-staged like ByteTrack: high-confidence detections are
matched to existing tracks first (IoU against a constant-velocity prediction,
Hungarian assignment); remaining tracks then get a second chance with the
low-confidence detections, which keeps a track alive while a face is briefly
blurred or partly hidden.  Only unmatched *high*-confidence detections start
new tracks, and a track is reported only after ``min_hits`` consecutive-ish
confirmations, which suppresses one-frame false positives.

Track IDs are unique **within one camera stream only**.  No appearance /
identity features are used, so people cannot be re-identified across cameras.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Sequence

import numpy as np
from scipy.optimize import linear_sum_assignment

from app.detection.types import Box, FaceDetection
from app.utils.image_utils import iou


@dataclass
class Track:
    id: int
    bbox: Box
    confidence: float
    created_ts: float
    last_update_ts: float
    hits: int = 1
    confirmed: bool = False
    velocity: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)  # per second, box coords
    matched_det_index: Optional[int] = None  # index into the detection list of the latest update()

    def predict(self, ts: float) -> Box:
        dt = max(0.0, min(ts - self.last_update_ts, 1.0))
        return tuple(self.bbox[i] + self.velocity[i] * dt for i in range(4))  # type: ignore[return-value]


def _iou_matrix(tracks: Sequence[Track], dets: Sequence[FaceDetection], ts: float) -> np.ndarray:
    m = np.zeros((len(tracks), len(dets)), dtype=np.float64)
    for i, t in enumerate(tracks):
        pb = t.predict(ts)
        for j, d in enumerate(dets):
            m[i, j] = iou(pb, d.bbox)
    return m


def _associate(tracks: Sequence[Track], dets: Sequence[FaceDetection], ts: float, min_iou: float
               ) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    if not tracks or not dets:
        return [], list(range(len(tracks))), list(range(len(dets)))
    sim = _iou_matrix(tracks, dets, ts)
    rows, cols = linear_sum_assignment(-sim)
    matches, used_t, used_d = [], set(), set()
    for r, c in zip(rows, cols):
        if sim[r, c] >= min_iou:
            matches.append((int(r), int(c)))
            used_t.add(int(r))
            used_d.add(int(c))
    return (matches, [i for i in range(len(tracks)) if i not in used_t],
            [j for j in range(len(dets)) if j not in used_d])


class FaceTracker:
    def __init__(self, *, high_threshold: float = 0.6, low_threshold: float = 0.3,
                 match_iou: float = 0.2, low_match_iou: float = 0.4,
                 max_lost_seconds: float = 1.5, min_hits: int = 2):
        self.high_threshold = high_threshold
        self.low_threshold = low_threshold
        self.match_iou = match_iou
        self.low_match_iou = low_match_iou
        self.max_lost_seconds = max_lost_seconds
        self.min_hits = min_hits
        self._tracks: list[Track] = []
        self._next_id = 1

    @property
    def tracks(self) -> list[Track]:
        return list(self._tracks)

    def update(self, detections: Sequence[FaceDetection], ts: float
               ) -> tuple[list[Track], list[Track]]:
        """Advance the tracker.

        Returns ``(updated_confirmed_tracks, removed_tracks)``; each updated track
        has ``matched_det_index`` set to its detection in ``detections``.
        """
        for t in self._tracks:
            t.matched_det_index = None
        high_idx = [i for i, d in enumerate(detections) if d.confidence >= self.high_threshold]
        low_idx = [i for i, d in enumerate(detections)
                   if self.low_threshold <= d.confidence < self.high_threshold]
        high = [detections[i] for i in high_idx]
        low = [detections[i] for i in low_idx]

        updated: list[Track] = []
        m1, un_tracks, un_high = _associate(self._tracks, high, ts, self.match_iou)
        for ti, di in m1:
            self._apply(self._tracks[ti], detections[high_idx[di]], ts, high_idx[di])
            updated.append(self._tracks[ti])

        remaining = [self._tracks[i] for i in un_tracks]
        m2, un_tracks2, _ = _associate(remaining, low, ts, self.low_match_iou)
        for ti, di in m2:
            self._apply(remaining[ti], detections[low_idx[di]], ts, low_idx[di])
            updated.append(remaining[ti])

        for di in un_high:
            det_i = high_idx[di]
            t = Track(id=self._next_id, bbox=detections[det_i].bbox, confidence=detections[det_i].confidence,
                      created_ts=ts, last_update_ts=ts, matched_det_index=det_i)
            self._next_id += 1
            if self.min_hits <= 1:
                t.confirmed = True
            self._tracks.append(t)
            if t.confirmed:
                updated.append(t)

        removed = [t for t in self._tracks if ts - t.last_update_ts > self.max_lost_seconds]
        removed_ids = {t.id for t in removed}
        self._tracks = [t for t in self._tracks if t.id not in removed_ids]
        return [t for t in updated if t.confirmed], [t for t in removed if t.confirmed]

    def _apply(self, t: Track, det: FaceDetection, ts: float, det_index: int) -> None:
        dt = ts - t.last_update_ts
        if dt > 1e-3:
            raw = tuple((det.bbox[i] - t.bbox[i]) / dt for i in range(4))
            # smooth the velocity estimate; clamp for robustness against jumps
            t.velocity = tuple(0.5 * t.velocity[i] + 0.5 * float(np.clip(raw[i], -2000, 2000))  # type: ignore[assignment]
                               for i in range(4))
        t.bbox = det.bbox
        t.confidence = det.confidence
        t.last_update_ts = ts
        t.hits += 1
        t.matched_det_index = det_index
        if t.hits >= self.min_hits:
            t.confirmed = True
