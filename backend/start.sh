#!/usr/bin/env sh
set -eu

echo "[twiggy-genie] Ensuring official dataset is present and validated..."
python -m scripts.fetch_dataset

echo "[twiggy-genie] Running Alembic migrations..."
alembic upgrade head

echo "[twiggy-genie] Seeding dataset idempotently..."
python -m scripts.seed

echo "[twiggy-genie] Starting Uvicorn on port ${PORT:-8000} (single worker for in-process rate limiter/SSE consistency)..."
exec uvicorn app.main:app \
  --host 0.0.0.0 \
  --port "${PORT:-8000}" \
  --workers 1 \
  --proxy-headers \
  --forwarded-allow-ips='*' \
  --timeout-keep-alive 75
