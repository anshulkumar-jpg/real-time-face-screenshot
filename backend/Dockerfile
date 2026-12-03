FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PYTHONDONTWRITEBYTECODE=1

# OpenCV / MediaPipe runtime libraries
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgles2 curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt

COPY backend backend
COPY scripts scripts
RUN mkdir -p models storage/snapshots storage/uploads \
    && useradd --system --uid 10001 lookcam && chown -R lookcam /app/storage /app/models
USER lookcam

# Models are downloaded into the mounted ./models volume on first start (see docker-entrypoint.sh)
COPY --chown=lookcam backend/docker-entrypoint.sh /app/docker-entrypoint.sh
WORKDIR /app/backend
EXPOSE 8000
# A single uvicorn worker: camera workers live in this process and must not be duplicated.
ENTRYPOINT ["/bin/sh", "/app/docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
