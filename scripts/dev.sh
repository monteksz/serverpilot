#!/usr/bin/env bash
# Local development helper: postgres + redis in docker, migrations, api and web.
set -Eeuo pipefail
cd "$(dirname "$0")/.."

command -v docker >/dev/null || { echo "docker is required" >&2; exit 1; }
[[ -f .env ]] || { echo "copy .env.example to .env first" >&2; exit 1; }

echo "[dev] starting postgres and redis"
docker compose up -d postgres redis

echo "[dev] waiting for postgres"
until docker compose exec -T postgres pg_isready -U "${POSTGRES_USER:-serverpilot}" >/dev/null 2>&1; do
  sleep 1
done

export SERVERPILOT_DATABASE_URL="postgresql+asyncpg://${POSTGRES_USER:-serverpilot}:${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD}@localhost:5432/${POSTGRES_DB:-serverpilot}"

echo "[dev] applying migrations"
(cd backend && alembic upgrade head)

echo "[dev] api on :8000, dashboard on :3000  (ctrl-c to stop)"
trap 'kill 0' EXIT
(cd backend && uvicorn serverpilot.main:app --reload --port 8000) &
(cd web && npm run dev) &
wait
