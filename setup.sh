#!/usr/bin/env bash
# Fresh Ubuntu 22.04/24.04 server: install ALL dependencies for this project.
#
#   git clone https://github.com/anshulkumar-jpg/real-time-face-screenshot.git
#   cd real-time-face-screenshot && bash setup.sh
#
# Installs: system packages, Python venv + backend requirements, the ML models,
# Node + frontend packages, and builds the frontend. Safe to re-run.
set -euo pipefail
cd "$(dirname "$0")"

echo "==> 1/5 System packages"
sudo apt-get update -y
sudo apt-get install -y git curl python3 python3-venv python3-pip postgresql libgl1 libglib2.0-0 ffmpeg
if ! command -v node >/dev/null || [ "$(node -p 'process.versions.node.split(".")[0]')" -lt 18 ]; then
  curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
  sudo apt-get install -y nodejs
fi

echo "==> 2/5 Python virtualenv + backend requirements"
python3 -m venv .venv
. .venv/bin/activate
pip install --upgrade pip
pip install -r backend/requirements.txt

echo "==> 3/5 Models (face detector, head pose)"
python scripts/download_models.py

echo "==> 4/5 Frontend packages + build"
(cd frontend && npm install --no-audit --no-fund && npm run build)

echo "==> 5/5 Config file"
if [ ! -f .env ]; then
  cp .env.example .env
  sed -i "s|^SECRET_KEY=.*|SECRET_KEY=$(python -c 'import secrets;print(secrets.token_urlsafe(48))')|" .env
  sed -i "s|^ENCRYPTION_KEY=.*|ENCRYPTION_KEY=$(python -c 'from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())')|" .env
  echo "Created .env with fresh keys. EDIT ADMIN_PASSWORD in .env before first start."
fi

cat <<'EOF'

Done. Next:
  1) nano .env                      # set ADMIN_PASSWORD (and POSTGRES_PASSWORD if used)
  2) Create the database (once):
       sudo -u postgres psql -c "CREATE USER lookcam WITH PASSWORD 'lookcam';" -c "CREATE DATABASE lookcam OWNER lookcam;"
       export DATABASE_URL=postgresql+psycopg://lookcam:lookcam@localhost:5432/lookcam
       python scripts/init_database.py
  3) Start backend:   cd backend && ../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
  4) Start frontend:  cd frontend && npx vite preview --host --port 5173
  Open http://<server-ip>:5173
EOF
