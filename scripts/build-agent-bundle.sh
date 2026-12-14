#!/usr/bin/env bash
# Build the agent bundle served at GET /downloads/serverpilot-agent.tar.gz.
#   ./scripts/build-agent-bundle.sh [output-dir]
set -Eeuo pipefail
cd "$(dirname "$0")/.."
OUT="${1:-downloads}"
mkdir -p "$OUT"
tar -czf "$OUT/serverpilot-agent.tar.gz" \
  --exclude=__pycache__ --exclude='*.pyc' --exclude=.pytest_cache \
  -C . agent
echo "wrote $OUT/serverpilot-agent.tar.gz ($(du -h "$OUT/serverpilot-agent.tar.gz" | cut -f1))"
