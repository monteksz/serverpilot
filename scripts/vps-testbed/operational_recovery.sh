#!/usr/bin/env bash
# Operational recovery test for the ServerPilot stack.
#
# Restarts each component for real and records what the platform did. Run it on the host that
# owns docker-compose.yml, with the agent installed on that host.
#
#   SP_AGENT_START='sudo runuser -u serverpilot -- /opt/serverpilot-agent/venv/bin/serverpilot-agent run --config /etc/serverpilot/agent.toml' \
#     ./scripts/vps-testbed/operational_recovery.sh
#
# Environment:
#   SP_BASE_URL     API base (default http://127.0.0.1:8010)
#   SP_COMPOSE      docker compose invocation (default "docker compose")
#   SP_SKIP_NET     set to 1 to skip the egress-blocking step
#   SP_AGENT_START  command that starts the agent again after step 5
#
# Evidence is written to docs/evidence/operational-recovery.log
set -uo pipefail
cd "$(dirname "$0")/../.."

BASE="${SP_BASE_URL:-http://127.0.0.1:8010}"
COMPOSE="${SP_COMPOSE:-docker compose}"
LOG="docs/evidence/operational-recovery.log"
mkdir -p docs/evidence
: >"$LOG"

log() { printf '%s\n' "$*" | tee -a "$LOG"; }
step() { log ""; log "=== $* ==="; log "time: $(date -u +%Y-%m-%dT%H:%M:%SZ)"; }

wait_health() {
  # /health answers 200 even while the database is down (by design, so containers do not
  # restart-loop), so "recovered" means the payload reports the database as ok.
  local deadline=$(( $(date +%s) + ${1:-120} )) body
  while [ "$(date +%s)" -lt "$deadline" ]; do
    body=$(curl -fsS --max-time 5 "$BASE/health" 2>/dev/null || true)
    case "$body" in
      *'"database":{"ok":true'*) return 0 ;;
    esac
    sleep 2
  done
  return 1
}

health() { curl -s --max-time 8 "$BASE/health"; }
stack()  { $COMPOSE ps --format '{{.Name}}={{.Status}}' | tr '\n' ' '; }

step "0. baseline"
log "health: $(health)"
log "stack: $(stack)"

step "1. API container restart"
$COMPOSE restart api >>"$LOG" 2>&1
if wait_health 120; then log "PASS API recovered: $(health)"; else log "FAIL API did not recover"; fi

step "2. PostgreSQL restart (data must survive)"
$COMPOSE restart postgres >>"$LOG" 2>&1
if wait_health 180; then log "PASS API reconnected to PostgreSQL: $(health)"; else log "FAIL database did not come back"; fi

step "3. Redis restart (broker must recover)"
$COMPOSE restart redis >>"$LOG" 2>&1
sleep 10
log "worker status: $(stack | tr ' ' '\n' | grep worker || echo missing)"
log "redis policy: $($COMPOSE exec -T redis redis-cli CONFIG GET maxmemory-policy 2>&1 | tr '\n' ' ')"

step "4. enqueue a task after the restarts"
$COMPOSE exec -T worker python -c "from serverpilot.worker.queue import enqueue_task; print(enqueue_task('serverpilot.maintenance'))" >>"$LOG" 2>&1
sleep 12
$COMPOSE logs --tail=120 worker 2>&1 | grep -iE "succeeded" | tail -2 >>"$LOG"
log "worker outcome recorded above"

step "5. agent process killed with SIGTERM, then restarted"
if pgrep -f "serverpilot-agent run" >/dev/null 2>&1; then
  sudo -n pkill -TERM -f "serverpilot-agent run" 2>/dev/null || pkill -TERM -f "serverpilot-agent run" 2>/dev/null
  sleep 5
  log "agent processes after SIGTERM: $(pgrep -fc 'serverpilot-agent run' 2>/dev/null || echo 0)"
  if [ -n "${SP_AGENT_START:-}" ]; then
    log "starting the agent again"
    nohup sh -c "$SP_AGENT_START" >>docs/evidence/agent-a.log 2>&1 &
    sleep 25
    log "agent processes after restart: $(pgrep -fc 'serverpilot-agent run' 2>/dev/null || echo 0)"
  else
    log "SP_AGENT_START not set: start the agent yourself, the state file is reused"
  fi
fi

step "6. network interruption for the agent egress to the API"
if [ "${SP_SKIP_NET:-0}" = "1" ]; then
  log "SKIP: SP_SKIP_NET=1"
else
  PORT="${BASE##*:}"
  case "$PORT" in ''|*[!0-9]*) PORT=8010 ;; esac
  if sudo -n iptables -I OUTPUT -p tcp --dport "$PORT" -j REJECT 2>/dev/null; then
    log "blocked egress to port $PORT for 25s"
    sleep 25
    log "agent log during the outage:"
    tail -3 docs/evidence/agent-a.log >>"$LOG"
    sudo -n iptables -D OUTPUT -p tcp --dport "$PORT" -j REJECT
    log "egress restored, waiting 30s for the agent to reconnect"
    sleep 30
    log "agent log after the outage:"
    tail -3 docs/evidence/agent-a.log >>"$LOG"
  else
    log "SKIP: iptables not permitted in this environment"
  fi
fi

step "7. SSH target network interruption"
if docker network disconnect serverpilot_backend sp-ssh-vps 2>/dev/null; then
  log "disconnected sp-ssh-vps from serverpilot_backend"
  docker network connect serverpilot_backend sp-ssh-vps 2>/dev/null && log "reconnected sp-ssh-vps"
else
  log "SKIP: sp-ssh-vps not attached"
fi

step "8. stack reboot - compose down then up, volumes kept"
$COMPOSE down >>"$LOG" 2>&1
$COMPOSE up -d >>"$LOG" 2>&1
if wait_health 240; then log "PASS health after reboot: $(health)"; else log "FAIL health after reboot"; fi
log "stack: $(stack)"

step "summary"
log "recovery evidence: $LOG"
