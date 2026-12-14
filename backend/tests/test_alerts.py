"""Alert rules, deduplication, recovery, acknowledgement and Telegram delivery."""

from __future__ import annotations

import httpx
import pytest
import respx

from tests.conftest import API, METRICS_PAYLOAD


async def _make_rule(client, admin, *, metric="cpu_percent", threshold=80.0, severity="warning"):
    response = await client.post(
        f"{API}/alerts/rules",
        json={
            "name": f"{metric} high",
            "metric": metric,
            "comparison": "gt",
            "threshold": threshold,
            "severity": severity,
            "cooldown_seconds": 60,
            "for_evaluations": 1,
        },
        headers=admin,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_rule_crud_and_validation(client, admin):
    rule = await _make_rule(client, admin)
    assert rule["metric"] == "cpu_percent"
    patched = await client.patch(
        f"{API}/alerts/rules/{rule['id']}", json={"threshold": 90.0}, headers=admin
    )
    assert patched.status_code == 200
    assert patched.json()["threshold"] == 90.0
    bad = await client.post(
        f"{API}/alerts/rules",
        json={"name": "svc", "metric": "service_down", "comparison": "gt", "threshold": 1},
        headers=admin,
    )
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "missing_target"
    deleted = await client.delete(f"{API}/alerts/rules/{rule['id']}", headers=admin)
    assert deleted.status_code == 204


async def test_threshold_breach_fires_alert_and_deduplicates(client, admin, server, agent):
    await _make_rule(client, admin, threshold=80.0)
    hot = dict(METRICS_PAYLOAD, cpu_percent=95.0)
    first = await client.post(
        f"{API}/agents/telemetry", json={"metrics": hot}, headers=agent["headers"]
    )
    assert first.status_code == 200
    assert first.json()["alerts_fired"] == 1
    second = await client.post(
        f"{API}/agents/telemetry", json={"metrics": hot}, headers=agent["headers"]
    )
    assert second.json()["alerts_fired"] == 0  # deduplicated while still open
    alerts = await client.get(f"{API}/alerts", headers=admin)
    assert alerts.json()["total"] == 1
    alert = alerts.json()["items"][0]
    assert alert["status"] == "firing"
    assert alert["severity"] == "warning"
    assert alert["value"] == 95.0


async def test_recovery_resolves_alert(client, admin, server, agent):
    await _make_rule(client, admin, threshold=80.0)
    hot = dict(METRICS_PAYLOAD, cpu_percent=95.0)
    await client.post(f"{API}/agents/telemetry", json={"metrics": hot}, headers=agent["headers"])
    cool = dict(METRICS_PAYLOAD, cpu_percent=10.0)
    response = await client.post(
        f"{API}/agents/telemetry", json={"metrics": cool}, headers=agent["headers"]
    )
    assert response.status_code == 200
    alerts = await client.get(f"{API}/alerts?status=resolved", headers=admin)
    assert alerts.json()["total"] == 1
    assert alerts.json()["items"][0]["resolved_at"] is not None


async def test_acknowledge_alert(client, admin, server, agent):
    await _make_rule(client, admin, threshold=80.0)
    await client.post(
        f"{API}/agents/telemetry",
        json={"metrics": dict(METRICS_PAYLOAD, cpu_percent=99.0)},
        headers=agent["headers"],
    )
    alerts = await client.get(f"{API}/alerts", headers=admin)
    alert_id = alerts.json()["items"][0]["id"]
    ack = await client.post(f"{API}/alerts/{alert_id}/acknowledge", headers=admin)
    assert ack.status_code == 200
    assert ack.json()["status"] == "acknowledged"
    again = await client.post(f"{API}/alerts/{alert_id}/acknowledge", headers=admin)
    assert again.status_code == 200


async def test_service_down_rule_uses_snapshot(client, admin, server, agent):
    created = await client.post(
        f"{API}/alerts/rules",
        json={
            "name": "cron down",
            "metric": "service_down",
            "comparison": "gt",
            "threshold": 1.0,
            "severity": "critical",
            "target": "cron.service",
            "cooldown_seconds": 60,
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    await client.post(
        f"{API}/agents/telemetry",
        json={
            "metrics": METRICS_PAYLOAD,
            "services": [
                {"name": "cron.service", "load_state": "loaded", "active_state": "inactive",
                 "sub_state": "dead", "is_active": False}
            ],
        },
        headers=agent["headers"],
    )
    alerts = await client.get(f"{API}/alerts", headers=admin)
    assert alerts.json()["total"] == 1
    assert "cron.service" in alerts.json()["items"][0]["title"]


async def test_telegram_config_masks_token_and_sends(client, admin):
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post("https://api.telegram.org/bot123456:TESTTOKEN/sendMessage").mock(
            return_value=httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})
        )
        saved = await client.put(
            f"{API}/alerts/telegram",
            json={"enabled": True, "chat_id": "-100999", "bot_token": "123456:TESTTOKEN"},
            headers=admin,
        )
        assert saved.status_code == 200, saved.text
        body = saved.json()
        assert body["has_token"] is True
        assert "TESTTOKEN" not in saved.text
        assert body["token_masked"].endswith("OKEN")

        test = await client.post(f"{API}/alerts/telegram/test", json={}, headers=admin)
        assert test.status_code == 200, test.text
        assert test.json()["ok"] is True
        assert route.called


async def test_telegram_failure_is_recorded_not_raised(client, admin, server, agent):
    with respx.mock(assert_all_called=False) as mock:
        mock.post("https://api.telegram.org/bot999:FAILTOKEN/sendMessage").mock(
            return_value=httpx.Response(400, json={"ok": False, "description": "chat not found"})
        )
        await client.put(
            f"{API}/alerts/telegram",
            json={"enabled": True, "chat_id": "-1001", "bot_token": "999:FAILTOKEN"},
            headers=admin,
        )
        await _make_rule(client, admin, metric="cpu_percent", threshold=50.0)
        response = await client.post(
            f"{API}/agents/telemetry",
            json={"metrics": dict(METRICS_PAYLOAD, cpu_percent=99.0)},
            headers=agent["headers"],
        )
        assert response.status_code == 200  # telemetry ingestion is never blocked by notifications
        notifications = await client.get(f"{API}/alerts/notifications", headers=admin)
        assert notifications.status_code == 200
        items = notifications.json()
        assert items and items[0]["status"] == "failed"
        assert "chat not found" in items[0]["error"]


async def test_offline_status_does_not_require_an_alert_rule(client, admin, server, agent):
    """Real-host finding: with no SERVER_OFFLINE rule the dashboard kept showing a dead host
    as online, and the overview counted it as up. Status must decay on its own; rules only
    decide who is notified.
    """
    from datetime import timedelta

    from serverpilot.core.config import settings
    from serverpilot.core.security import utcnow
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from serverpilot.db.session import session_scope
    from serverpilot.models import Server
    from serverpilot.services import alerts as alerts_service

    async def _load(db):
        # `agent` must be eager-loaded: touching it lazily inside async code raises
        # MissingGreenlet, which is exactly what this test hit first.
        return (
            await db.execute(
                select(Server).options(selectinload(Server.agent)).where(Server.id == server["id"])
            )
        ).scalar_one()

    async with session_scope() as db:
        row = await _load(db)
        row.last_seen_at = utcnow() - timedelta(seconds=settings.agent_offline_after_seconds + 60)
        if row.agent is not None:
            row.agent.last_heartbeat_at = utcnow() - timedelta(
                seconds=settings.agent_offline_after_seconds + 60
            )
        await db.flush()
        await alerts_service.check_offline_servers(db)

    detail = (await client.get(f"{API}/servers/{server['id']}", headers=admin)).json()
    assert detail["status"] == "offline", detail
    assert (detail.get("agent") or {}).get("status") == "offline", detail["agent"]

    # Recovery: fresh telemetry flips both back without any rule in play.
    async with session_scope() as db:
        row = await _load(db)
        row.last_seen_at = utcnow()
        if row.agent is not None:
            row.agent.last_heartbeat_at = utcnow()
        await db.flush()
        await alerts_service.check_offline_servers(db)

    detail = (await client.get(f"{API}/servers/{server['id']}", headers=admin)).json()
    assert detail["status"] == "online", detail
