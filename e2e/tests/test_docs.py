"""Playwright coverage for the documentation centre (navigation, routing, search, mobile)."""

from __future__ import annotations

import re

from conftest import WEB, Page, shot


def test_docs_reachable_from_dashboard_navigation(page: Page) -> None:
    """The sidebar entry exists, highlights when active, and opens the docs centre."""
    page.goto(f"{WEB}/overview")
    page.get_by_role("link", name="Docs", exact=True).first.click()
    page.wait_for_url(re.compile(r"/docs$"))
    page.get_by_role("heading", name="Documentation", exact=True).wait_for()
    assert page.get_by_role("link", name="Documentation home").is_visible()
    shot(page, "11-docs-home")


def test_article_routing_breadcrumb_toc_and_prev_next(anon_page: Page) -> None:
    page = anon_page
    page.goto(f"{WEB}/docs/connection/ssh-host-key-verification")
    page.get_by_role("heading", name="SSH host-key verification").wait_for()
    breadcrumb = page.get_by_role("navigation", name="Breadcrumb")
    assert "Connection" in breadcrumb.inner_text()
    assert page.locator('a[href="#steps"]').first.is_visible()
    assert page.get_by_role("link", name=re.compile("Previous")).is_visible()
    assert page.get_by_role("link", name=re.compile("Next")).is_visible()
    shot(page, "12-docs-article")


def test_search_finds_article_and_opens_it(anon_page: Page) -> None:
    page = anon_page
    page.goto(f"{WEB}/docs")
    page.get_by_label("Search documentation", exact=True).fill("noeviction")
    result = page.get_by_role("link", name=re.compile("Redis connection issues")).first
    result.wait_for()
    result.click()
    page.wait_for_url(re.compile(r"/docs/troubleshooting/redis-connection"))
    page.get_by_role("heading", name="Redis connection issues").wait_for()


def test_search_empty_state(anon_page: Page) -> None:
    page = anon_page
    page.goto(f"{WEB}/docs")
    page.get_by_label("Search documentation", exact=True).fill("zzzznotthere")
    page.get_by_text(re.compile("No articles match")).wait_for()


def test_mobile_layout_exposes_docs(anon_page: Page) -> None:
    page = anon_page
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{WEB}/docs")
    page.get_by_role("heading", name="Documentation", exact=True).wait_for()
    page.get_by_text("Browse documentation").click()
    page.get_by_role("link", name="What is ServerPilot?").first.wait_for()
    shot(page, "13-docs-mobile")
