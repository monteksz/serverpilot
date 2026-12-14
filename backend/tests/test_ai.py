"""AI provider adapters, chat, diagnosis and app-level safety rules."""

from __future__ import annotations

import json

import httpx
import respx

from tests.conftest import API, METRICS_PAYLOAD

OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
OPENAI_URL = "https://api.example-ai.test/v1/chat/completions"


async def _seed_metrics(client, agent):
    await client.post(
        f"{API}/agents/telemetry",
        json={
            "metrics": dict(METRICS_PAYLOAD, cpu_percent=88.0, memory_percent=91.0),
            "processes": [
                {"pid": 900, "name": "python3", "cpu_percent": 70.0, "memory_percent": 40.0}
            ],
        },
        headers=agent["headers"],
    )


async def test_create_ollama_provider_and_health_check(client, admin):
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(OLLAMA_URL).mock(
            return_value=httpx.Response(200, json={"message": {"content": "ok"}})
        )
        created = await client.post(
            f"{API}/ai/providers",
            json={"name": "local-ollama", "kind": "ollama", "base_url": "http://127.0.0.1:11434",
                  "model": "llama3.1:8b", "is_default": True},
            headers=admin,
        )
        assert created.status_code == 201, created.text
        provider_id = created.json()["id"]
        assert created.json()["has_api_key"] is False
        health = await client.post(f"{API}/ai/providers/{provider_id}/test", headers=admin)
        assert health.status_code == 200
        assert health.json()["ok"] is True
        assert route.called


async def test_api_key_is_encrypted_and_masked(client, admin):
    created = await client.post(
        f"{API}/ai/providers",
        json={"name": "cloud", "kind": "openai_compatible", "base_url": "https://api.example-ai.test/v1",
              "model": "gpt-4o-mini", "api_key": "sk-secret-value-123456"},
        headers=admin,
    )
    assert created.status_code == 201
    assert created.json()["has_api_key"] is True
    assert "sk-secret-value-123456" not in created.text
    from sqlalchemy import select

    from serverpilot.db.session import session_scope
    from serverpilot.models import AIProvider

    async with session_scope() as db:
        row = (await db.execute(select(AIProvider))).scalar_one()
        assert row.api_key_encrypted.startswith("v1:")
        assert "sk-secret" not in row.api_key_encrypted


async def test_chat_uses_provider_and_records_usage(client, admin, server, agent):
    await _seed_metrics(client, agent)
    with respx.mock(assert_all_called=False) as mock:
        mock.post(OPENAI_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": "FACT: CPU is 88%. Recommendation: inspect python3."}}],
                    "usage": {"prompt_tokens": 120, "completion_tokens": 40},
                },
            )
        )
        provider = await client.post(
            f"{API}/ai/providers",
            json={"name": "cloud", "kind": "openai_compatible",
                  "base_url": "https://api.example-ai.test/v1", "model": "gpt-4o-mini",
                  "api_key": "sk-test", "is_default": True},
            headers=admin,
        )
        assert provider.status_code == 201
        response = await client.post(
            f"{API}/ai/chat",
            json={"server_id": server["id"], "message": "why is CPU high?"},
            headers=admin,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert "CPU is 88%" in body["message"]["content"]
        assert body["conversation_id"]
        providers = await client.get(f"{API}/ai/providers", headers=admin)
        assert providers.json()[0]["total_requests"] == 1
        assert providers.json()[0]["total_prompt_tokens"] == 120


async def test_chat_without_provider_is_clear_error(client, admin, server):
    response = await client.post(
        f"{API}/ai/chat", json={"server_id": server["id"], "message": "hello"}, headers=admin
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "no_provider"


async def test_provider_failure_returns_502(client, admin, server):
    with respx.mock(assert_all_called=False) as mock:
        mock.post(OLLAMA_URL).mock(return_value=httpx.Response(500, text="model not loaded"))
        await client.post(
            f"{API}/ai/providers",
            json={"name": "local", "kind": "ollama", "base_url": "http://127.0.0.1:11434",
                  "model": "missing", "is_default": True, "max_retries": 0},
            headers=admin,
        )
        response = await client.post(
            f"{API}/ai/chat", json={"server_id": server["id"], "message": "status?"}, headers=admin
        )
        assert response.status_code == 502
        assert response.json()["error"]["code"] == "ai_provider_error"


async def test_diagnosis_parses_json_and_proposal_needs_approval(client, admin, server, agent):
    await _seed_metrics(client, agent)
    diagnosis_payload = {
        "summary": "CPU and memory are both above 85%; python3 dominates." ,
        "findings": [
            {"title": "High CPU", "severity": "warning", "evidence": "cpu_percent=88.0",
             "detail": "sustained load"}
        ],
        "recommendations": [
            {"title": "Restart the worker", "rationale": "frees memory",
             "evidence": "memory_percent=91.0", "proposed_operation": "restart_service",
             "proposed_params": {"name": "cron.service"}},
            {"title": "Investigate manually", "rationale": "needs a human",
             "evidence": "python3 at 70%", "proposed_operation": None},
        ],
    }
    with respx.mock(assert_all_called=False) as mock:
        mock.post(OLLAMA_URL).mock(
            return_value=httpx.Response(
                200, json={"message": {"content": json.dumps(diagnosis_payload)}}
            )
        )
        await client.post(
            f"{API}/ai/providers",
            json={"name": "local", "kind": "ollama", "base_url": "http://127.0.0.1:11434",
                  "model": "llama3.1:8b", "is_default": True},
            headers=admin,
        )
        diagnosis = await client.post(
            f"{API}/ai/diagnosis", json={"server_id": server["id"]}, headers=admin
        )
        assert diagnosis.status_code == 200, diagnosis.text
        body = diagnosis.json()
        assert body["findings"][0]["title"] == "High CPU"
        assert body["evidence"]["latest_sample"]["cpu_percent"] == 88.0
        assert body["model"] == "llama3.1:8b"

        proposal = await client.post(
            f"{API}/ai/diagnoses/{body['id']}/propose?recommendation_index=0", headers=admin
        )
        assert proposal.status_code == 200, proposal.text
        assert proposal.json()["requires_approval"] is True
        job = await client.get(
            f"{API}/management/jobs/{proposal.json()['job_id']}", headers=admin
        )
        assert job.json()["status"] == "awaiting_approval"
        assert job.json()["ai_initiated"] is True

        noop = await client.post(
            f"{API}/ai/diagnoses/{body['id']}/propose?recommendation_index=1", headers=admin
        )
        assert noop.status_code == 422
