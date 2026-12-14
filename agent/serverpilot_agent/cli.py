"""Command line entry point for the agent."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys

from serverpilot_agent import __version__
from serverpilot_agent.collectors import collect_metrics, collect_snapshots
from serverpilot_agent.config import load_config
from serverpilot_agent.runner import AgentRunner


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="serverpilot-agent", description="ServerPilot agent")
    parser.add_argument("--version", action="version", version=f"serverpilot-agent {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run the agent (enroll first if needed)")
    run.add_argument("--config", help="path to agent.toml")
    run.add_argument("--token", help="enrollment token (if not enrolled yet)")

    enroll = sub.add_parser("enroll", help="enroll this host and store credentials")
    enroll.add_argument("--config", help="path to agent.toml")
    enroll.add_argument("--token", required=True, help="single-use enrollment token")

    check = sub.add_parser("check", help="collect once and print JSON (no network)")
    check.add_argument("--config", help="path to agent.toml")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = load_config(getattr(args, "config", None))
    logging.basicConfig(
        level=getattr(logging, config.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    if args.command == "check":
        payload = {
            "metrics": collect_metrics(config.enabled_collectors),
            "snapshots": collect_snapshots(config.enabled_collectors, config.process_limit),
        }
        print(json.dumps(payload, indent=2, default=str))
        return 0

    token = getattr(args, "token", None)
    runner = AgentRunner(config, token)
    if args.command == "enroll":
        # Enrollment and cleanup must share one event loop: the httpx client's connections
        # are bound to the loop that created them, so a second asyncio.run() aborts with
        # "Event loop is closed" and makes a successful enrollment exit non-zero (which
        # broke the installer's `set -e` on every real host).
        async def _enroll_and_close() -> None:
            try:
                await runner.enroll(args.token)
            finally:
                await runner.client.close()

        asyncio.run(_enroll_and_close())
        print("enrolled; credentials stored in", config.state_path)
        return 0

    try:
        asyncio.run(runner.run())
    except KeyboardInterrupt:  # pragma: no cover
        return 130
    except SystemExit as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 0
