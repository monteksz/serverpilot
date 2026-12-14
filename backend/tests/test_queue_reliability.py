"""Redis/Celery reliability (Phase 2 findings).

The broker must not evict queued tasks, and an enqueue failure must be visible instead
of silently dropping an approved operation.
"""

from __future__ import annotations

import logging
import pathlib
import types

import pytest
import yaml

from serverpilot.core import config as config_module
from serverpilot.worker import queue as queue_module
from serverpilot.worker.celery_app import celery_app
from tests.conftest import API, wait_for_job

COMPOSE = pathlib.Path(__file__).resolve().parents[2] / "docker-compose.yml"


def compose() -> dict:
    return yaml.safe_load(COMPOSE.read_text())


# ------------------------------------------------------------------ configuration

def test_redis_is_configured_as_a_broker_not_a_cache():
    redis_service = compose()["services"]["redis"]
    command = " ".join(str(part) for part in redis_service["command"])
    assert "noeviction" in command, "allkeys-lru would evict queued Celery messages"
    assert "allkeys-lru" not in command
    assert "--maxmemory " in command or "--maxmemory\n" in command
    assert "--appendonly" in command


def test_redis_has_liveness_probe_and_restart_policy():
    redis_service = compose()["services"]["redis"]
    assert redis_service["restart"] == "unless-stopped"
    assert "healthcheck" in redis_service
    assert "ping" in " ".join(str(part) for part in redis_service["healthcheck"]["test"]).lower()


def test_broker_and_result_backend_use_separate_databases():
    env = compose()["x-api-env"]
    broker = env["SERVERPILOT_CELERY_BROKER_URL"]
    backend = env["SERVERPILOT_CELERY_RESULT_BACKEND"]
    cache = env["SERVERPILOT_REDIS_URL"]
    assert broker.rsplit("/", 1)[-1] == "1"
    assert backend.rsplit("/", 1)[-1] == "2"
    assert cache.rsplit("/", 1)[-1] == "0"
    assert broker != backend


def test_celery_delivery_and_retention_settings_are_safe():
    conf = celery_app.conf
    assert conf.task_acks_late is True
    assert conf.task_reject_on_worker_lost is True
    assert conf.worker_prefetch_multiplier == 1
    # Results must expire: an unbounded result backend fights noeviction.
    assert 0 < int(conf.result_expires) <= 24 * 3600
    # Visibility timeout must exceed the longest catalog operation timeout (120s).
    assert conf.broker_transport_options["visibility_timeout"] >= 300
    assert conf.task_default_queue == "serverpilot"


# ------------------------------------------------------------------ enqueue helper

def test_enqueue_reports_success(monkeypatch):
    monkeypatch.setattr(
        queue_module.celery_app, "send_task",
        lambda *a, **k: types.SimpleNamespace(id="task-123"),
    )
    result = queue_module.enqueue_task("serverpilot.dispatch_job", "abc")
    assert result.ok is True
    assert result.task_id == "task-123"
    assert result.error is None


def test_enqueue_failure_is_returned_not_raised(monkeypatch, caplog):
    def boom(*args, **kwargs):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(queue_module.celery_app, "send_task", boom)
    with caplog.at_level(logging.WARNING):
        result = queue_module.enqueue_task("serverpilot.dispatch_job", "abc")
    assert result.ok is False
    assert result.failed is True
    assert "ConnectionError" in (result.error or "")
    assert "could not enqueue" in caplog.text


def test_broker_mode_reflects_configuration(monkeypatch):
    assert queue_module.broker_mode() == "in-process"
    monkeypatch.setattr(config_module.settings, "celery_dispatch_enabled", True)
    assert queue_module.broker_mode() == "celery"


async def test_health_endpoint_reports_dispatch_mode(client):
    response = await client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["dispatch"]["mode"] in {"in-process", "celery"}
    assert "scheduler_in_process" in body["dispatch"]


# ------------------------------------------------------------------ integration

async def test_approved_job_falls_back_to_in_process_when_broker_is_down(
    client, admin, server, agent, monkeypatch
):
    monkeypatch.setattr(config_module.settings, "celery_dispatch_enabled", True)

    def boom(*args, **kwargs):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(queue_module.celery_app, "send_task", boom)

    created = await client.post(
        f"{API}/management/jobs",
        json={"server_id": server["id"], "operation": "get_processes", "params": {"limit": 3}},
        headers=admin,
    )
    assert created.status_code == 201, created.text
    job_id = created.json()["id"]

    finished = await wait_for_job(client, admin, job_id, timeout=20)
    assert finished["status"] == "succeeded", finished
    messages = [log["message"] for log in finished["logs"]]
    assert any("enqueue failed" in message for message in messages), messages
    assert any("falling back to in-process dispatch" in message for message in messages)
    assert finished["result"]["count"] >= 1


async def test_celery_enabled_dispatch_records_the_broker_task(client, admin, server, agent, monkeypatch):
    monkeypatch.setattr(config_module.settings, "celery_dispatch_enabled", True)
    monkeypatch.setattr(
        queue_module.celery_app, "send_task",
        lambda *a, **k: types.SimpleNamespace(id="task-celery-1"),
    )

    created = await client.post(
        f"{API}/management/jobs",
        json={"server_id": server["id"], "operation": "get_system_metrics", "params": {}},
        headers=admin,
    )
    assert created.status_code == 201, created.text
    job_id = created.json()["id"]
    detail = await client.get(f"{API}/management/jobs/{job_id}", headers=admin)
    messages = [log["message"] for log in detail.json()["logs"]]
    assert any("task-celery-1" in message for message in messages), messages
