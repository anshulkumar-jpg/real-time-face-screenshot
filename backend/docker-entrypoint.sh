#!/bin/sh
set -e
cd /app
python scripts/download_models.py
cd /app/backend
alembic upgrade head
exec "$@"
