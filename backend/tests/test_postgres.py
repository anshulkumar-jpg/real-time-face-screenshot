"""PostgreSQL integration: Alembic migrations + snapshot persistence on a real PostgreSQL server.

Skipped unless TEST_POSTGRES_URL is set, e.g.
    TEST_POSTGRES_URL=postgresql+psycopg://lookcam:lookcam@127.0.0.1:5432/lookcam_test pytest tests/test_postgres.py
The target database is DROPPED AND RECREATED (schema public) -- use a dedicated test database.
"""
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

from app.main import create_app
from conftest import BACKEND, login, make_settings, needs_models, wait_for
from helpers import write_video

PG = os.environ.get("TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not PG, reason="TEST_POSTGRES_URL not set")


def alembic_cfg():
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", PG.replace("%", "%%"))
    return cfg


@pytest.fixture
def pg_db():
    eng = create_engine(PG)
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    yield eng
    eng.dispose()


def test_migrations_create_schema_with_indexes_and_downgrade(pg_db):
    command.upgrade(alembic_cfg(), "head")
    insp = inspect(pg_db)
    assert {"cameras", "snapshot_events", "system_config", "video_jobs", "users"} <= set(insp.get_table_names())
    idx = {i["name"]: i["column_names"] for i in insp.get_indexes("snapshot_events")}
    assert idx["ix_snapshot_events_camera_time"] == ["camera_id", "event_time"]
    assert idx["ix_snapshot_events_tracking_id"] == ["tracking_id"]
    assert idx["ix_snapshot_events_event_time"] == ["event_time"]
    cols = {c["name"]: c for c in insp.get_columns("snapshot_events")}
    assert "TIME ZONE" in str(cols["event_time"]["type"]).upper() or getattr(cols["event_time"]["type"], "timezone", False)
    assert not any("blob" in str(c["type"]).lower() or "bytea" in str(c["type"]).lower() for c in cols.values())  # no image binaries
    command.downgrade(alembic_cfg(), "base")
    assert set(inspect(pg_db).get_table_names()) <= {"alembic_version"}
    command.upgrade(alembic_cfg(), "head")


@needs_models
def test_snapshot_is_persisted_in_postgres(pg_db, tmp_path):
    command.upgrade(alembic_cfg(), "head")
    s = make_settings(tmp_path, database_url=PG)                       # no auto-create: relies on the migration
    app = create_app(s, run_background=False)
    with TestClient(app) as c:
        h = login(c)
        v = write_video(tmp_path / "v.mp4", [("face", 3)])
        job = c.post("/api/v1/video/upload", files={"file": ("v.mp4", v.read_bytes())}, headers=h).json()
        assert wait_for(lambda: c.get(f"/api/v1/video/jobs/{job['id']}", headers=h).json()["status"] == "completed", 120)
        items = c.get("/api/v1/snapshots", headers=h).json()["items"]
        assert len(items) == 1
        sid = items[0]["id"]
        assert c.get(f"/api/v1/snapshots/{sid}/image", headers=h).status_code == 200
    with pg_db.connect() as conn:
        row = conn.execute(text("SELECT camera_id, tracking_id, event_time, face_path, original_path, camera_config, "
                                "pg_typeof(event_time)::text AS coltype FROM snapshot_events WHERE id = :i"), {"i": sid}).one()
        # timestamptz stores the UTC instant; psycopg renders it in the *session* time zone, so compare instants
        from datetime import datetime, timedelta, timezone
        assert row.coltype == "timestamp with time zone"
        assert abs(datetime.now(timezone.utc) - row.event_time) < timedelta(minutes=10)
        assert row.camera_id.startswith("upload_")
        assert row.face_path.endswith("_face.jpg") and not row.face_path.startswith("/")
        assert row.camera_config["max_yaw_angle"] == 20
        # duplicate event ids are rejected by the primary key
        with pytest.raises(Exception):
            conn.execute(text("INSERT INTO snapshot_events (id, camera_id, tracking_id, event_type, event_time, "
                              "face_confidence, yaw, pitch, roll, look_duration_seconds, face_path, original_path, "
                              "bbox, camera_config, details) VALUES (:i,'c',1,'camera_look',now(),0.9,0,0,0,1,'a','b',"
                              "'{}','{}','{}')"), {"i": sid})
