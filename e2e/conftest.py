"""Playwright end-to-end harness for the running ServerPilot stack.

Prerequisites:
  * API on SERVERPILOT_E2E_API_URL   (default http://127.0.0.1:8000)
  * dashboard on SERVERPILOT_E2E_WEB_URL (default http://127.0.0.1:3000)
  * an administrator account: SERVERPILOT_E2E_EMAIL / SERVERPILOT_E2E_PASSWORD
  * at least one registered server with a live agent (tests skip otherwise)

Run:  playwright install chromium && pytest e2e
"""

from __future__ import annotations

import os
import pathlib

import pytest
from playwright.sync_api import Browser, Page, sync_playwright

WEB = os.environ.get("SERVERPILOT_E2E_WEB_URL", "http://127.0.0.1:3000")
API = os.environ.get("SERVERPILOT_E2E_API_URL", "http://127.0.0.1:8000")
EMAIL = os.environ.get("SERVERPILOT_E2E_EMAIL", "e2e@example.com")
PASSWORD = os.environ.get("SERVERPILOT_E2E_PASSWORD", "E2ePassword!2026")
ARTIFACTS = pathlib.Path(__file__).resolve().parent / "artifacts"
ARTIFACTS.mkdir(exist_ok=True)


@pytest.fixture(scope="session")
def browser() -> Browser:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(args=["--no-sandbox"])
        yield browser
        browser.close()


@pytest.fixture(scope="session")
def credentials() -> dict[str, str]:
    return {"email": EMAIL, "password": PASSWORD}


def _login(page: Page, credentials: dict[str, str]) -> None:
    page.goto(f"{WEB}/login", wait_until="networkidle")
    page.get_by_label("Email").fill(credentials["email"])
    page.get_by_label("Password").fill(credentials["password"])
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_url("**/overview", timeout=15_000)


@pytest.fixture
def page(browser: Browser, credentials: dict[str, str]) -> Page:
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    page.set_default_timeout(15_000)
    _login(page, credentials)
    yield page
    context.close()


@pytest.fixture
def anon_page(browser: Browser) -> Page:
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    page.set_default_timeout(15_000)
    yield page
    context.close()


def shot(page: Page, name: str) -> pathlib.Path:
    path = ARTIFACTS / f"{name}.png"
    page.screenshot(path=str(path), full_page=True)
    return path
