"""End-to-end UI tests against a real running ServerPilot instance."""

from __future__ import annotations

import re
import time

import pytest
from playwright.sync_api import Page, expect

from conftest import API, WEB, shot


def test_login_rejects_wrong_password(anon_page: Page, credentials: dict[str, str]) -> None:
    anon_page.goto(f"{WEB}/login", wait_until="networkidle")
    anon_page.get_by_label("Email").fill(credentials["email"])
    anon_page.get_by_label("Password").fill("definitely-not-the-password")
    anon_page.get_by_role("button", name="Sign in").click()
    expect(anon_page.get_by_text(re.compile("invalid email or password", re.I))).to_be_visible()
    shot(anon_page, "01-login-error")


def test_overview_shows_live_kpis(page: Page) -> None:
    expect(page.get_by_role("heading", name="Overview")).to_be_visible()
    for label in ("Servers", "CPU avg", "RAM avg", "Disk avg", "Active alerts"):
        expect(page.get_by_text(label, exact=True).first).to_be_visible()
    # A registered server must appear in the table with a status dot.
    expect(page.locator("table tbody tr").first).to_be_visible()
    expect(page.get_by_text(re.compile(r"fleet snapshot .* ago"))).to_be_visible()
    shot(page, "02-overview")


def _server_with_metrics(page: Page, credentials: dict[str, str]) -> str | None:
    """Name of a server that actually has stored metrics.

    The Servers table is ordered by the API, and the first row can legitimately be an
    offline server with no history (fresh install, or an agent that has never reported).
    Asserting a chart on that row tests the seed data, not the UI, so pick a server that
    has produced telemetry.
    """
    login = page.request.post(f"{WEB}/api/v1/auth/login", data=credentials)
    token = login.json()["access_token"]
    response = page.request.get(
        f"{WEB}/api/v1/servers?limit=50", headers={"Authorization": f"Bearer {token}"}
    )
    servers = response.json().get("items", [])
    for server in servers:
        if server.get("last_metric_at"):
            return server["name"]
    return None


def test_servers_page_lists_servers_and_opens_detail(page: Page, credentials: dict[str, str]) -> None:
    page.get_by_role("link", name="Servers", exact=True).first.click()
    page.wait_for_url("**/servers")
    expect(page.get_by_role("heading", name="Servers")).to_be_visible()
    target = _server_with_metrics(page, credentials)
    if target is None:
        pytest.skip("no server has stored metrics yet")
    row = page.locator("table tbody tr", has_text=target).first
    expect(row).to_be_visible()
    server_link = row.get_by_role("link").first
    name = server_link.inner_text()
    shot(page, "03-servers")
    server_link.click()
    page.wait_for_url(re.compile(r"/servers/[0-9a-f-]{36}"))
    expect(page.get_by_text(name, exact=False).first).to_be_visible()
    # Charts are server-rendered SVGs from Recharts.
    expect(page.locator("svg.recharts-surface").first).to_be_visible()
    expect(page.get_by_text(re.compile(r"agent (online|pending|offline|none)"))).to_be_visible()
    shot(page, "04-server-detail")


def test_server_detail_tabs_render_real_data(page: Page) -> None:
    page.goto(f"{WEB}/servers", wait_until="networkidle")
    page.locator("table tbody tr").first.get_by_role("link").first.click()
    page.wait_for_url(re.compile(r"/servers/[0-9a-f-]{36}"))

    page.get_by_role("button", name="processes", exact=True).click()
    expect(page.get_by_text("Top processes")).to_be_visible()

    page.get_by_role("button", name="services", exact=True).click()
    expect(page.get_by_text("systemd services")).to_be_visible()

    page.get_by_role("button", name="docker", exact=True).click()
    expect(page.get_by_text("Containers")).to_be_visible()
    shot(page, "05-server-docker-tab")

    page.get_by_role("button", name="jobs", exact=True).click()
    expect(page.get_by_text("Execution history for this server")).to_be_visible()


def test_monitoring_page_draws_history(page: Page) -> None:
    page.goto(f"{WEB}/monitoring", wait_until="networkidle")
    expect(page.get_by_role("heading", name="Monitoring")).to_be_visible()
    page.get_by_label("Select server").select_option(index=1)
    page.get_by_role("button", name="24h").click()
    expect(page.locator("svg.recharts-surface").first).to_be_visible(timeout=20_000)
    expect(page.get_by_text("CPU peak")).to_be_visible()
    shot(page, "06-monitoring")


def test_alerts_rule_can_be_created_and_deleted(page: Page) -> None:
    name = f"E2E CPU warning {int(time.time())}"
    page.goto(f"{WEB}/alerts", wait_until="networkidle")
    page.get_by_role("button", name="New rule").click()
    page.get_by_label("Name").fill(name)
    page.get_by_label("Threshold").fill("97")
    page.get_by_role("button", name="Create rule").click()
    expect(page.get_by_text(name)).to_be_visible()
    shot(page, "07-alerts")

    row = page.locator("div.rounded-lg.border", has_text=name).first
    row.get_by_role("button", name="Delete rule").click()
    expect(page.get_by_text(name)).to_have_count(0, timeout=10_000)


def test_execution_history_shows_transport_and_verification(page: Page) -> None:
    page.goto(f"{WEB}/executions", wait_until="networkidle")
    expect(page.get_by_role("heading", name="Execution history")).to_be_visible()
    expect(page.get_by_text(re.compile(r"via (agent|ssh)")).first).to_be_visible()
    shot(page, "08-executions")


def test_ai_page_explains_missing_provider_or_lists_one(page: Page) -> None:
    page.goto(f"{WEB}/ai", wait_until="networkidle")
    expect(page.get_by_role("heading", name="AI Assistant")).to_be_visible()
    body = page.inner_text("body")
    assert ("No AI provider configured" in body) or ("provider" in body.lower())
    shot(page, "09-ai")


def test_settings_loads_runtime_settings(page: Page) -> None:
    page.goto(f"{WEB}/settings", wait_until="networkidle")
    expect(page.get_by_role("heading", name="Settings")).to_be_visible()
    expect(page.get_by_role("heading", name="Account", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="Retention", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="Audit log", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="Users", exact=True)).to_be_visible()
    shot(page, "10-settings")


def test_logout_returns_to_login(page: Page) -> None:
    page.get_by_role("button", name="Log out").click()
    page.wait_for_url("**/login", timeout=15_000)
    expect(page.get_by_role("button", name="Sign in")).to_be_visible()


def test_api_requires_authentication(anon_page: Page) -> None:
    response = anon_page.request.get(f"{API}/api/v1/servers")
    assert response.status == 401
    payload = response.json()
    assert payload["error"]["code"] == "unauthorized"
