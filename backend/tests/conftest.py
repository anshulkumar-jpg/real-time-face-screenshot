import os
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault("PASSWORD_HASH_ITERATIONS", "1000")
os.environ.setdefault("ENVIRONMENT", "test")
BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(Path(__file__).parent))

from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.database.models import User  # noqa: E402
from app.main import create_app  # noqa: E402
from app.utils.security import hash_password  # noqa: E402
from helpers import FakeStream, blank, facing_obs, scripted_processor  # noqa: E402

MODELS = BACKEND.parent / "models"
models_present = (MODELS / "face_detection/face_detection_yunet_2023mar.onnx").is_file() and \
                 (MODELS / "head_pose/face_landmarker.task").is_file()
needs_models = pytest.mark.skipif(not models_present, reason="run `python scripts/download_models.py` first")


def make_settings(tmp_path: Path, **overrides) -> Settings:
    base = dict(
        environment="test", database_url=f"sqlite:///{tmp_path / 'test.db'}",
        snapshot_storage_path=tmp_path / "snaps", upload_storage_path=tmp_path / "uploads",
        models_dir=MODELS, secret_key="test-secret-key-0123456789-0123456789", admin_password="test-password",
        password_hash_iterations=1000, display_timezone="Asia/Kolkata", max_cameras=3,
    )
    base.update(overrides)
    return Settings(**base)


@pytest.fixture
def settings(tmp_path):
    return make_settings(tmp_path)


def login(client: TestClient, username="admin", password="test-password") -> dict:
    r = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def fake_client(settings):
    """App with scripted (model-free) streams and processors. ``client.script`` controls the face."""
    state = {"script": lambda i: [facing_obs()], "streams": []}

    def stream_factory(spec):
        s = FakeStream([blank()] * 20000, delay=0.01)
        state["streams"].append(s)
        return s

    def processor_factory():
        return scripted_processor(lambda i: state["script"](i))

    app = create_app(settings, stream_factory=stream_factory, processor_factory=processor_factory,
                     run_background=False)
    with TestClient(app) as c:
        c.state = state
        c.ctx = app.state.ctx
        c.headers_admin = login(c)
        with c.ctx.session_factory() as db:
            db.add(User(username="viewer", role="viewer", password_hash=hash_password("viewer-pass", 1000)))
            db.commit()
        c.headers_viewer = login(c, "viewer", "viewer-pass")
        yield c


@pytest.fixture
def real_client(settings):
    """App with the real detection models."""
    app = create_app(settings, run_background=False)
    with TestClient(app) as c:
        c.ctx = app.state.ctx
        c.headers_admin = login(c)
        yield c


def wait_for(predicate, timeout=10.0, interval=0.05):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = predicate()
        if v:
            return v
        time.sleep(interval)
    return predicate()
