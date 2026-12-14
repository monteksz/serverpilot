"""Agent collector tests (real psutil, graceful degradation)."""

from __future__ import annotations

import pytest

from serverpilot_agent.collectors import collect_metrics, collect_snapshots, get


def test_cpu_collector_reports_cores_and_percent():
    data = get("cpu").collect()
    assert data["cpu_count"] >= 1
    assert data["cpu_percent"] is None or 0 <= data["cpu_percent"] <= 100
    assert data["cpu_per_core"] is None or len(data["cpu_per_core"]) >= 1


def test_memory_collector_consistency():
    data = get("memory").collect()
    assert data["memory_total"] > 0
    assert 0 <= data["memory_percent"] <= 100
    assert data["memory_used"] <= data["memory_total"]


def test_disk_collector_totals_match_filesystems():
    data = get("disk").collect()
    assert isinstance(data["filesystems"], list)
    if data["filesystems"]:
        assert data["disk_total"] >= data["disk_used"] > 0
        assert 0 <= data["disk_percent"] <= 100


def test_network_collector_reports_interfaces():
    data = get("network").collect()
    assert isinstance(data["interfaces"], list)
    assert data["net_rx_bytes"] >= 0


def test_system_collector_identity_is_present():
    data = get("system").collect()
    assert data["hostname"]
    assert data["kernel_version"]
    assert data["architecture"]
    assert data["uptime_seconds"] is None or data["uptime_seconds"] > 0


def test_system_is_collected_even_when_not_enabled():
    payload = collect_metrics(("cpu",))
    assert payload.get("hostname")


def test_processes_collector_respects_limit():
    data = get("processes").collect(limit=5)
    assert len(data["processes"]) <= 5
    assert data["count"] >= len(data["processes"])
    if data["processes"]:
        first = data["processes"][0]
        assert first["pid"] > 0
        assert "name" in first


def test_services_collector_degrades_without_systemd():
    result = get("services").collect()
    assert isinstance(result["services"], list)
    if result["available"]:
        for unit in result["services"]:
            assert unit["name"].endswith((".service", ".socket", ".target", ".timer", ".mount", ".path", ".slice", ".scope"))
    else:
        assert result["reason"]


def test_docker_collector_never_raises():
    result = get("docker").collect()
    assert "available" in result
    assert isinstance(result["containers"], list)


def test_snapshots_respect_enabled_collectors():
    snapshots = collect_snapshots(("processes",), process_limit=3)
    assert len(snapshots["processes"]) <= 3
    assert "services" not in snapshots


def test_broken_collector_does_not_break_the_others(monkeypatch):
    def boom():
        raise RuntimeError("collector exploded")

    monkeypatch.setattr(get("memory"), "collect", boom)
    payload = collect_metrics(("cpu", "memory", "disk"))
    assert "memory_error" in payload
    assert payload.get("cpu_count")
