"""Network interface collector."""

from __future__ import annotations

from typing import Any

import psutil


def collect() -> dict[str, Any]:
    interfaces: list[dict[str, Any]] = []
    rx_total = tx_total = 0
    try:
        counters = psutil.net_io_counters(pernic=True)
    except Exception:
        counters = {}
    try:
        addresses = psutil.net_if_addrs()
    except Exception:
        addresses = {}
    for name, counter in counters.items():
        entry = {
            "name": name,
            "rx_bytes": counter.bytes_recv,
            "tx_bytes": counter.bytes_sent,
            "rx_packets": counter.packets_recv,
            "tx_packets": counter.packets_sent,
            "rx_errors": counter.errin,
            "tx_errors": counter.errout,
            "rx_dropped": getattr(counter, "dropin", None),
            "tx_dropped": getattr(counter, "dropout", None),
        }
        if name in addresses:
            entry["addresses"] = [addr.address for addr in addresses[name]]
        interfaces.append(entry)
        if name != "lo":
            rx_total += counter.bytes_recv
            tx_total += counter.bytes_sent
    return {
        "interfaces": interfaces,
        "net_rx_bytes": rx_total,
        "net_tx_bytes": tx_total,
    }
