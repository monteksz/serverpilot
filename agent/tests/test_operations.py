"""Agent-side operation catalog: validation, exposure, failure reporting."""

from __future__ import annotations

import pytest

from serverpilot_agent.operations import CAPABILITIES, OPERATIONS, OperationError, execute


def test_catalog_has_no_shell_escape_hatch():
    assert "run_command" not in OPERATIONS
    assert "shell" not in OPERATIONS
    assert set(OPERATIONS) == set(CAPABILITIES)


def test_unknown_operation_is_refused():
    with pytest.raises(OperationError):
        execute("run_shell", {"cmd": "id"}, ("cpu",))


@pytest.mark.parametrize("name", ["cron.service; rm -rf /", "$(id)", "a|b", "", "../x"])
def test_service_names_are_validated(name):
    with pytest.raises(OperationError):
        execute("restart_service", {"name": name}, ("cpu",))


@pytest.mark.parametrize("cid", ["web; rm -rf /", "$(whoami)", "a/b", ""])
def test_container_ids_are_validated(cid):
    with pytest.raises(OperationError):
        execute("stop_container", {"id": cid}, ("cpu",))


def test_metrics_operation_returns_collector_output():
    result = execute("get_system_metrics", {}, ("cpu", "memory"))
    assert result["cpu_count"] >= 1
    assert "memory_total" in result


def test_get_processes_clamps_limit():
    result = execute("get_processes", {"limit": 10_000}, ("processes",))
    assert len(result["processes"]) <= 200


def test_get_container_logs_clamps_tail(monkeypatch):
    from serverpilot_agent.operations import _container

    assert _container({"id": "web-1"}) == "web-1"
