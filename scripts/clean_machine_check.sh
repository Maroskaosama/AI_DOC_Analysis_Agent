#!/usr/bin/env bash
# Phase 5 gate: does a fresh clone start with one command and answer a cited question?
#
#   scripts/clean_machine_check.sh                 # full: real models (first run downloads ~4 GB)
#   scripts/clean_machine_check.sh --fake          # quick: fake model, no Ollama (what CI does), ~5 min
#   scripts/clean_machine_check.sh --ref phase-5-submission --keep
#
# Clones the repository into a temporary folder (default: this checkout's origin, at the current branch),
# copies .env.example to .env, runs `docker compose up -d --build` under its own project name, waits for the
# services, runs the cited-Q&A smoke test, lists the provisioned Grafana dashboards, runs the traffic simulator
# if the compose file has it, then removes the stack and its volumes (unless --keep).
#
# Uses the fixed ports 8501, 3000, 4317, 4318 and 11434: stop any other AI Doc stack first, and do NOT run this
# while a real-model experiment is using the compose Ollama.
set -euo pipefail

MODE=full KEEP=0 REF="" REPO="" SESSIONS=300
while [ $# -gt 0 ]; do
  case "$1" in
    --fake) MODE=fake ;;
    --keep) KEEP=1 ;;
    --ref) REF="$2"; shift ;;
    --repo) REPO="$2"; shift ;;
    --sessions) SESSIONS="$2"; shift ;;
    -h|--help) sed -n 2,14p "$0"; exit 0 ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
  shift
done

HERE="$(cd "$(dirname "$0")/.." && pwd)"
REPO="${REPO:-$(git -C "$HERE" remote get-url origin)}"
REF="${REF:-$(git -C "$HERE" rev-parse --abbrev-ref HEAD)}"
WORK="$(mktemp -d -t aidoc-clean-XXXXXX)"
PROJECT=aidoc-clean
step() { printf '\n== %s\n' "$*"; }
fail() { printf '\nCLEAN-MACHINE CHECK FAILED: %s\n' "$*" >&2; exit 1; }

for port in 8501 3000 4318 11434; do
  if (exec 3<>/dev/tcp/127.0.0.1/$port) 2>/dev/null; then
    fail "port $port is already in use: stop the other stack first (and never during a running experiment)"
  fi
done

cleanup() {
  if [ "$KEEP" = 0 ]; then
    step "removing the stack and its volumes"
    (cd "$WORK/repo" 2>/dev/null && docker compose -p "$PROJECT" --profile sim down -v --remove-orphans >/dev/null 2>&1) || true
    rm -rf "$WORK"
  else
    echo "kept: $WORK/repo (docker compose -p $PROJECT down -v to remove)"
  fi
}
trap cleanup EXIT

step "fresh clone of $REPO at $REF"
git clone --quiet "$REPO" "$WORK/repo" || fail "git clone failed"
cd "$WORK/repo"
git checkout --quiet "$REF" || fail "ref $REF not found (push it first)"
echo "commit $(git rev-parse --short HEAD)"
cp .env.example .env
test -z "$(git ls-files .env)" || fail ".env is tracked by git"

step "docker compose config"
docker compose -p "$PROJECT" config -q || fail "docker compose config failed"

START=$(date +%s)
if [ "$MODE" = fake ]; then
  export LLM_MODEL=fake
  step "docker compose up (fake model, no Ollama)"
  docker compose -p "$PROJECT" up -d --build --no-deps otel-lgtm mcp app || fail "docker compose up failed"
else
  step "docker compose up (real models; the first run downloads them)"
  docker compose -p "$PROJECT" up -d --build || fail "docker compose up failed"
fi

step "waiting for the app and Grafana"
ok=0
for _ in $(seq 1 180); do
  if curl -fsS http://localhost:8501/_stcore/health >/dev/null 2>&1 && curl -fsS http://localhost:3000/api/health >/dev/null 2>&1; then
    ok=1; break
  fi
  sleep 5
done
[ "$ok" = 1 ] || { docker compose -p "$PROJECT" ps; docker compose -p "$PROJECT" logs --tail 50 app mcp; fail "services did not come up in 15 min"; }
echo "up after $(( $(date +%s) - START )) s"
docker compose -p "$PROJECT" ps

step "smoke test: one cited answer through app -> MCP -> model"
passed=0
for _ in $(seq 1 20); do
  if docker compose -p "$PROJECT" exec -T app python -m scripts.smoke_qa; then passed=1; break; fi
  sleep 3
done
[ "$passed" = 1 ] || { docker compose -p "$PROJECT" logs --tail 80 app mcp; fail "smoke test did not pass"; }

step "Grafana dashboards provisioned from the repo"
GRAFANA_USER="${GRAFANA_USER:-admin}" GRAFANA_PASSWORD="${GRAFANA_PASSWORD:-admin}" python3 - <<'PY'
import base64, json, os, urllib.request
token = base64.b64encode(f"{os.environ['GRAFANA_USER']}:{os.environ['GRAFANA_PASSWORD']}".encode()).decode()
req = urllib.request.Request("http://localhost:3000/api/search?type=dash-db", headers={"Authorization": "Basic " + token})
d = json.load(urllib.request.urlopen(req, timeout=10))
print(len(d), "dashboards:", ", ".join(x["title"] for x in d) or "-")
PY

if docker compose -p "$PROJECT" --profile sim config --services | grep -qx simulator; then
  step "traffic simulator: $SESSIONS sessions with faults (fake model) into the same Grafana"
  SIM_LLM_MODEL=fake docker compose -p "$PROJECT" --profile sim run --rm simulator --sessions "$SESSIONS" --fault-rate 0.15 --concurrency 4 \
    | tail -5
else
  step "traffic simulator: not in this compose file yet (comes with the Phase 3 PR)"
fi

printf '\nCLEAN-MACHINE CHECK PASSED (%s mode, commit %s, %s s)\n' "$MODE" "$(git rev-parse --short HEAD)" "$(( $(date +%s) - START ))"
