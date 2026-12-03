from app.detection.types import FaceDetection
from app.tracking.face_tracker import FaceTracker


def D(x, y=100, w=100, conf=0.9):
    return FaceDetection((x, y, x + w, y + w), conf)


def test_track_is_confirmed_after_min_hits_and_keeps_its_id():
    t = FaceTracker(min_hits=2)
    tr, _ = t.update([D(100)], 0.0)
    assert tr == []                                  # tentative: one-frame false positives are ignored
    tr, _ = t.update([D(104)], 0.1)
    assert [x.id for x in tr] == [1]
    for i in range(2, 30):
        tr, _ = t.update([D(100 + 4 * i)], i * 0.1)
        assert [x.id for x in tr] == [1]


def test_two_faces_get_distinct_ids_that_do_not_swap():
    t = FaceTracker(min_hits=1)
    ids = {}
    for i in range(20):
        tr, _ = t.update([D(50 + 3 * i), D(400 - 3 * i)], i * 0.1)
        for x in tr:
            ids.setdefault(round(x.bbox[0] / 300), set()).add(x.id)
    assert ids[0] == {1} and ids[1] == {2}


def test_track_survives_short_gap_but_not_long_gap():
    t = FaceTracker(min_hits=1, max_lost_seconds=1.0)
    t.update([D(100)], 0.0)
    t.update([], 0.5)
    tr, _ = t.update([D(102)], 0.9)
    assert [x.id for x in tr] == [1]                 # re-associated within the lost buffer
    t.update([], 1.0)
    _, removed = t.update([], 3.0)
    assert [x.id for x in removed] == [1]
    tr, _ = t.update([D(100)], 3.1)
    assert [x.id for x in tr] == [2]                 # a new face => a new id


def test_low_confidence_detection_keeps_existing_track_alive_but_cannot_create_one():
    t = FaceTracker(min_hits=1, high_threshold=0.6, low_threshold=0.3)
    t.update([D(100, conf=0.9)], 0.0)
    tr, _ = t.update([D(103, conf=0.4)], 0.1)        # second-stage association
    assert [x.id for x in tr] == [1]
    t2 = FaceTracker(min_hits=1, high_threshold=0.6, low_threshold=0.3)
    tr, _ = t2.update([D(100, conf=0.4)], 0.0)
    assert tr == [] and t2.tracks == []


def test_matched_detection_index_points_to_the_right_detection():
    t = FaceTracker(min_hits=1)
    t.update([D(50), D(400)], 0.0)
    tr, _ = t.update([D(402), D(52)], 0.1)           # detector order changed
    by_id = {x.id: x.matched_det_index for x in tr}
    assert by_id == {1: 1, 2: 0}
