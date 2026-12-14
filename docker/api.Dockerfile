# syntax=docker/dockerfile:1
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1     PYTHONUNBUFFERED=1     PIP_NO_CACHE_DIR=1

RUN apt-get update     && apt-get install -y --no-install-recommends curl     && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY backend/pyproject.toml /app/pyproject.toml
COPY backend/serverpilot /app/serverpilot
COPY backend/alembic /app/alembic
COPY backend/alembic.ini /app/alembic.ini

RUN pip install --no-cache-dir -e .

# Run as an unprivileged user.
RUN useradd --create-home --shell /usr/sbin/nologin serverpilot     && chown -R serverpilot:serverpilot /app
USER serverpilot

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3     CMD curl -fsS http://127.0.0.1:8000/health || exit 1

CMD ["uvicorn", "serverpilot.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
