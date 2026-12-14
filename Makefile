SHELL := /bin/bash
VENV ?= .venv
PY := $(VENV)/bin/python
PIP := $(VENV)/bin/pip
TEST_DB ?= postgresql+asyncpg://postgres:testpostgres@localhost:55432/serverpilot_test

.PHONY: help venv dev install test test-backend test-agent test-web lint format up down logs migrate revision seed clean

help:
	@echo "ServerPilot targets:"
	@echo "  make install       create venv and install backend + agent + web deps"
	@echo "  make dev           run api (reload) and dashboard (dev) side by side"
	@echo "  make test          backend + agent + web test suites"
	@echo "  make up / down     docker compose stack"
	@echo "  make migrate       alembic upgrade head"
	@echo "  make revision m=…  autogenerate a migration"

$(VENV)/bin/activate:
	python3 -m venv $(VENV)
	$(PIP) install --upgrade pip

venv: $(VENV)/bin/activate

install: venv
	$(PIP) install -e "backend[dev]" -e agent
	cd web && npm install

dev:
	@echo "api:  http://localhost:8000/api/docs"
	@echo "web:  http://localhost:3000"
	@(cd backend && ../$(VENV)/bin/uvicorn serverpilot.main:app --reload --port 8000) & 	 (cd web && npm run dev) & wait

test: test-backend test-agent test-web

test-backend:
	cd backend && SERVERPILOT_TEST_DATABASE_URL="$(TEST_DB)" ../$(VENV)/bin/pytest -q

test-agent:
	cd agent && ../$(VENV)/bin/pytest -q

test-web:
	cd web && npm test -- --run

lint:
	$(VENV)/bin/python -m compileall -q backend/serverpilot agent/serverpilot_agent
	cd web && npx tsc --noEmit

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f api dashboard

migrate:
	cd backend && ../$(VENV)/bin/alembic upgrade head

revision:
	cd backend && ../$(VENV)/bin/alembic revision --autogenerate -m "$(m)"

clean:
	rm -rf $(VENV) web/node_modules web/.next backend/.pytest_cache .pytest_cache
