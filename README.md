# AI-Based CCTV Camera Look Detection & Automatic Snapshot System

Watches RTSP cameras, USB webcams and uploaded video files. When a person looks toward a camera for a
sustained moment, the system saves three images — **face crop, original frame, annotated frame** — plus
metadata, once per look, with a cooldown. A React dashboard manages cameras, shows live annotated video and
browses snapshots.

> **Privacy.** The system detects faces and head pose only. There is **no face recognition, no identity
> matching and no biometric template storage.** Tracking IDs are short-lived per-camera integers. Snapshots are
> images of identifiable people: they are only served to authenticated users, are never exposed as public
> files, and are deleted automatically after `IMAGE_RETENTION_DAYS`. Check local law and signage requirements
> before deploying.

![Illustration of the live view: face boxes with tracking ID, FACING / UNCERTAIN state and head pose](docs/images/live-view-illustration.svg)

*Illustration (not a real camera frame): each detected face shows its tracking ID, `FACING` / `UNCERTAIN` state and yaw / pitch / roll.*

## Contents
1. [How it works](#how-it-works) · 2. [Stack](#stack) · 3. [Install](#install) · 4. [Models](#models) ·
5. [Run](#run) · 6. [Using it](#using-it) · 7. [Configuration](#configuration) · 8. [API](#api) ·
9. [GPU](#gpu) · 10. [Benchmarks](#benchmarks) · 11. [Testing](#testing) · 12. [Troubleshooting](#troubleshooting) ·
13. [Known limitations](#known-limitations)

## How it works

```
source (RTSP / webcam / file)
  -> capture thread (auto-reconnect, exponential backoff, bounded drop-oldest queue)
  -> processing thread @ PROCESSING_FPS
       face detection (YuNet)  ->  head pose + reliability (MediaPipe Face Landmarker, 478 landmarks)
       -> face tracking (ByteTrack-style IoU tracker, Hungarian assignment)
       -> camera-facing check (|yaw-offset| <= MAX_YAW, |pitch-offset| <= MAX_PITCH, confidence, size)
       -> decision engine (look timer, grace period, once per look, cooldown)
       -> snapshot queue (bounded) -> writer threads -> storage/ + PostgreSQL
  -> FastAPI  <->  React dashboard
```

* **Decision engine.** A snapshot fires only after the face has been continuously camera-facing for
  `MIN_LOOK_DURATION_SECONDS` (short uncertain frames are tolerated for 0.4 s). One snapshot per look episode;
  after a snapshot, no new one for that person for `SNAPSHOT_COOLDOWN_SECONDS`. If the tracker assigns a new ID
  to a face at the same place right after a snapshot, the cooldown is inherited (spatial overlap only — no
  appearance features are used). If the snapshot queue is full, the trigger is rolled back and retried rather
  than lost silently.
* **Per-camera calibration.** A camera mounted above the door sees "looking at the lens" as a non-zero yaw/pitch.
  Each camera has its own thresholds and `yaw_offset`/`pitch_offset`. The dashboard's *Calibrate from face looking
  at camera* button measures the current pose and stores it as the offset.
* **Storage.** `storage/snapshots/<camera_id>/<YYYY-MM-DD>/<event>_{face,original,annotated}.jpg`. Timestamps are
  stored in UTC and displayed in `DISPLAY_TIMEZONE`. The storage layer is an interface
  (`app/storage/file_storage.py`) so S3/MinIO can be added without touching callers.
* **Security.** JWT bearer auth (roles `admin` / `viewer`), login lockout after 5 failures in 5 minutes, RTSP
  credentials encrypted at rest (Fernet) and masked in all API responses and logs, images fetched with the bearer
  token (or a short-lived stream token for MJPEG).

## Stack

Python 3.12+, FastAPI, SQLAlchemy 2 + Alembic, PostgreSQL 16, OpenCV (YuNet face detector), MediaPipe (head pose),
SciPy; React 18 + TypeScript + Vite + MUI; Docker Compose + nginx.

## Install

### Option A — Docker Compose (recommended)

```bash
cp .env.example .env
# edit .env: set SECRET_KEY, ENCRYPTION_KEY, ADMIN_PASSWORD, POSTGRES_PASSWORD
docker compose up --build
```
Open <http://localhost:8080> and sign in as `ADMIN_USERNAME` / `ADMIN_PASSWORD`. The backend container downloads
the models into `./models` on first start, then runs `alembic upgrade head`. Snapshots persist in `./storage`.

NVIDIA GPU host: see [GPU](#gpu) — `docker compose -f docker-compose.yml -f docker-compose.gpu.yml up --build`.

### Option B — Ubuntu (native)

```bash
sudo apt install -y python3.12 python3.12-venv postgresql libgl1 libglib2.0-0 nodejs npm   # Node 18+
sudo -u postgres psql -c "CREATE USER lookcam WITH PASSWORD 'lookcam';" -c "CREATE DATABASE lookcam OWNER lookcam;"

python3.12 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt
python scripts/download_models.py
cp .env.example .env            # for native runs export the variables, e.g.  set -a; source .env; set +a
export DATABASE_URL=postgresql+psycopg://lookcam:lookcam@localhost:5432/lookcam
python scripts/init_database.py
```

### Option C — Windows 10/11 (WSL2)

1. In an elevated PowerShell: `wsl --install -d Ubuntu`, reboot, open Ubuntu.
2. Follow **Option B** inside Ubuntu. For Docker, install Docker Desktop and enable *Use the WSL 2 based engine*,
   then use Option A from the Ubuntu shell.
3. USB webcams are not visible inside WSL2 by default (they need `usbipd-win`); RTSP cameras and video files work
   without extra setup. To use a webcam natively, run the backend on Windows Python instead and use `--type webcam`.

## Models

`python scripts/download_models.py` fetches (idempotent, `--force` to re-download, SHA-256 checked where a hash is pinned):

| File | Purpose |
|---|---|
| `face_detection/face_detection_yunet_2023mar.onnx` | default face detector (OpenCV Zoo, `cv2.FaceDetectorYN`) |
| `head_pose/face_landmarker.task` | MediaPipe Face Landmarker: landmarks + head pose |
| `face_detection/blaze_face_short_range.tflite` | only for `FACE_DETECTOR_BACKEND=mediapipe` |

Check the model licences (Apache-2.0 / MIT at time of writing) for your use.

## Run

Native development (three terminals, venv active, `DATABASE_URL` exported):

```bash
# 1. backend  (ADMIN_PASSWORD creates the first admin on first start)
export ADMIN_PASSWORD='choose-a-strong-one'
cd backend && uvicorn app.main:app --host 0.0.0.0 --port 8000

# 2. frontend (dev server proxies /api to :8000)
cd frontend && npm install && npm run dev        # http://localhost:5173

# 3. optional: additional users
python scripts/create_user.py alice --role viewer
```

Production frontend: `cd frontend && npm run build` (output in `frontend/dist`, served by nginx in Compose).
Run **one** uvicorn worker — camera workers live in the backend process.

## Using it

* **Add an RTSP camera** — Cameras → *Add camera* → type `rtsp`, URL such as
  `rtsp://user:password@192.168.1.20:554/stream1`. Use *Test connection* before saving. The password is encrypted
  and never shown again.
* **Add a USB webcam** — type `webcam`, source = device index (`0`).
* **Check from the command line (no DB writes)** — useful for tuning thresholds:
  `python scripts/test_camera.py --type rtsp --source "rtsp://..." --seconds 20 --save-debug debug.jpg`
* **Calibrate** — open Live view, have one person look into the lens, press *Calibrate*. Then walk the scene and
  adjust *max yaw/pitch* per camera until only intentional looks trigger.
* **Upload a video** — Cameras → *Upload video*, choose a file and (optionally) a camera whose settings to use.
  Progress appears as a job; results land in the gallery. Timing uses video time, not wall-clock.
* **Snapshots** — gallery with camera/date filters and pagination; click a card for the face, original and
  annotated images and metadata (yaw/pitch/roll, confidence, look duration, tracking ID, UTC and local time).
* **Where files live** — `storage/snapshots/` (not served statically; only through authenticated API endpoints).

## Configuration

Environment variables (see `.env.example`; defaults in `backend/app/config.py`). The detection values are the
*global defaults*, editable at runtime on the Settings page (stored in the `system_config` table) and overridable
per camera.

| Variable | Default | Meaning |
|---|---|---|
| `FACE_CONFIDENCE_THRESHOLD` | 0.60 | minimum detector score |
| `MAX_YAW_ANGLE` / `MAX_PITCH_ANGLE` | 20 / 20 | tolerated head angle from the camera axis (°) |
| `MIN_LOOK_DURATION_SECONDS` | 0.75 | continuous look before a snapshot |
| `SNAPSHOT_COOLDOWN_SECONDS` | 10 | gap between snapshots of the same person |
| `PROCESSING_FPS` | 8 | analysed frames per second per camera |
| `MIN_FACE_SIZE_PX` | 48 | smaller faces are ignored (pose is unreliable) |
| `IMAGE_RETENTION_DAYS` | 30 | automatic deletion of old snapshots |
| `MAX_CAMERAS` | 8 | hard cap; also bounded by CPU |
| `INFERENCE_CONCURRENCY` | 2 | simultaneous inferences across all cameras |
| `GPU_DEVICE` | cpu | see [GPU](#gpu) |
| `SECRET_KEY`, `ENCRYPTION_KEY` | – | **required in production** (the app refuses to start with the dev secret) |
| `DISPLAY_TIMEZONE` | UTC | IANA name, e.g. `Asia/Kolkata` |
| `DATABASE_URL` | postgresql+psycopg://… | PostgreSQL connection string |

Migrations: `python scripts/init_database.py` (or `cd backend && alembic upgrade head`); new migration:
`alembic revision --autogenerate -m "message"`.

## API

Interactive docs at `http://localhost:8000/docs` (via Compose: `http://localhost:8080/api/v1/...`; the dev backend
exposes `/docs` directly). All endpoints below are under `/api/v1` and need `Authorization: Bearer <token>` except login.

| Method & path | Purpose |
|---|---|
| `POST /auth/login`, `GET /auth/me` | sign in / current user |
| `GET/POST /cameras`, `GET/PATCH/DELETE /cameras/{id}` | camera CRUD |
| `POST /cameras/test`, `POST /cameras/{id}/test` | connection test |
| `POST /cameras/{id}/start`, `/stop`; `GET /cameras/{id}/status` | worker control and health |
| `POST /cameras/{id}/calibrate`; `GET /cameras/{id}/tracks` | calibration and live tracks |
| `POST /cameras/{id}/stream-token`; `GET /cameras/{id}/live` | MJPEG annotated stream |
| `GET /snapshots`, `GET/DELETE /snapshots/{id}`, `/image`, `/face`, `/annotated` | snapshot access |
| `POST /video/upload`; `GET /video/jobs`, `/video/jobs/{id}`; `POST /video/jobs/{id}/stop` | video analysis |
| `GET/PATCH /config`; `GET /stats`, `/metrics` | global settings, dashboard stats, metrics |
| `GET /health` (no `/api/v1`) | liveness |

## GPU

Honest summary: **by default everything runs on CPU.** `GPU_DEVICE=cuda` only takes effect if your OpenCV build
has CUDA/DNN support (the pip wheels do not); the MediaPipe wheels used for head pose run on CPU. Run
`python scripts/check_gpu.py` to see what is actually available (`nvidia-smi`, OpenCV CUDA devices). If CUDA is
requested but unavailable, the backend logs a warning and falls back to CPU; `GET /api/v1/config` reports the
device actually in use (`detector_device`). For Docker with NVIDIA, install the NVIDIA Container Toolkit, use
`docker-compose.gpu.yml`, and build the image with a CUDA-enabled OpenCV.

## Benchmarks

Measured with `python scripts/benchmark.py --frames 100 --scale 0.5 1 2` on the development sandbox
(2 vCPU x86_64, CPU only, one face, one thread) — raw output in `docs/benchmark_sandbox.txt`:

| Input | p50 | p95 | Note |
|---|---|---|---|
| 256x256 | 2.9 ms | 6.1 ms | face below `MIN_FACE_SIZE_PX`, so head pose is skipped (not representative) |
| 512x512 | 29.6 ms | 36.2 ms | detection + head pose |
| 1024x1024 | 62.8 ms | 81.9 ms | detection + head pose |

These are latencies of the detection pipeline on a still image, not end-to-end camera throughput. Run the
script on your own hardware and footage; the numbers will differ. Because processing runs at
`PROCESSING_FPS` (default 8), a single CPU core handles roughly one 1080p-class camera at that rate; add cores or
lower `PROCESSING_FPS` for more cameras.

## Testing

```bash
cd backend
python -m pytest -q                                    # unit, API, worker and real-model e2e tests (SQLite)
TEST_POSTGRES_URL=postgresql+psycopg://user:pw@localhost:5432/test_db python -m pytest -q   # + migrations/persistence on PostgreSQL
cd ../frontend && npm run build                        # type-check + production build
```
Last full run in the development sandbox: 147 backend tests passed (including PostgreSQL 16). The e2e tests use
a public-domain NASA portrait (`backend/tests/data/astronaut.jpg`) with real models; "looking away" is simulated by
shifting the calibration offsets, since no footage of real look-away behaviour was available.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Camera stuck in `reconnecting` | Run `scripts/test_camera.py`; check URL, credentials, network, that the camera allows another RTSP client. Try `RTSP_BACKEND=gstreamer` only if OpenCV was built with GStreamer. |
| Webcam fails in Docker/WSL2 | Containers and WSL2 do not see USB devices by default; run natively or pass `--device /dev/video0`. |
| Backend exits: "SECRET_KEY must be set" | Set `SECRET_KEY` in `.env` (production mode). |
| `models not found` | Run `python scripts/download_models.py` (needs internet access). |
| No snapshots although faces are visible | Open Live view: the *Detected faces* table shows the reason (`yaw_out_of_range`, `face_too_small`, …). Calibrate or raise the angle limits. |
| Dashboard shows login loop | Token expired or `SECRET_KEY` changed; sign in again. |
| Live view is choppy through a proxy | Disable proxy buffering for `/api/` (the bundled nginx does). |
| Large uploads fail | Raise `client_max_body_size` (nginx) and `MAX_UPLOAD_MB`. |

## Known limitations

* **Not tested with real hardware.** No RTSP camera or USB webcam was available during development. RTSP
  reconnection, webcam capture and long-run behaviour were verified only with simulated streams and video files.
  Validate on your own cameras before relying on it.
* **Docker images were not built or run** in the development sandbox (no Docker daemon); `docker compose config`
  validates, but expect to fix small environment-specific issues on first build.
* **Thresholds are starting values.** 20°/20°/0.75 s/10 s come from the specification; accuracy against real
  CCTV footage (low resolution, wide angles, IR night mode) has not been measured. Head pose is less reliable for
  small, blurred or heavily rotated faces; those frames are marked uncertain and do not trigger.
* **Occlusion handling is limited.** Masks, hats and sunglasses may degrade landmarks; the reliability score
  reduces but does not eliminate false positives/negatives. Optional eye gaze is experimental.
* **CPU only by default** (see [GPU](#gpu)); throughput depends on resolution and core count.
* **Video-job snapshots** store the processing-time timestamp as `event_time`; the position inside the video is
  recorded separately in the metadata.
* Tracking can swap IDs in crowded or fast-moving scenes; cooldown inheritance reduces duplicate snapshots but
  cannot guarantee none.
* Single-process design: one backend instance owns all camera workers (no horizontal scaling).
* The UI uses MUI components rather than a custom design system. Local-filesystem storage only; the storage
  interface is ready for S3/MinIO but no such backend is shipped.
