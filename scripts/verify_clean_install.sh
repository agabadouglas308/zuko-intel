#!/usr/bin/env bash
#
# Clean-install verification for ZukoIntel.
#
# Proves that a fresh database can be migrated from zero, that the app
# boots under production settings (DEBUG=false), and that a mission can
# be created, approved by a second admin, and flown to completion.
#
# Uses a scratch database and a non-default port; never touches the
# development database. Safe to run in CI.
#
#   ./scripts/verify_clean_install.sh
#   CLEAN_DB=zuko_ci CLEAN_PORT=8011 KEEP_DB=1 ./scripts/verify_clean_install.sh
#
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

PG_CONTAINER="${PG_CONTAINER:-zuko_postgres}"
PG_USER="${PG_USER:-zuko}"
PG_PASSWORD="${PG_PASSWORD:-zuko123}"
PG_HOST="${PG_HOST:-127.0.0.1}"
PG_PORT="${PG_PORT:-5432}"
CLEAN_DB="${CLEAN_DB:-zuko_clean}"
APP_PORT="${CLEAN_PORT:-8010}"
KEEP_DB="${KEEP_DB:-0}"
BASE="http://127.0.0.1:${APP_PORT}"
DATABASE_URL="postgresql+psycopg://${PG_USER}:${PG_PASSWORD}@${PG_HOST}:${PG_PORT}/${CLEAN_DB}"

export DATABASE_URL

LOG_FILE="$(mktemp -t zuko-clean-install.XXXXXX.log)"
SERVER_PID=""

fail() { echo "FAIL: $*" >&2; exit 1; }
step() { echo; echo "== $* =="; }

cleanup() {
  if [[ -n "$SERVER_PID" ]] && kill -0 "$SERVER_PID" 2>/dev/null; then
    kill "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
  fi
  if [[ "$KEEP_DB" != "1" ]]; then
    docker exec "$PG_CONTAINER" psql -U "$PG_USER" -d postgres -q \
      -c "DROP DATABASE IF EXISTS ${CLEAN_DB};" >/dev/null 2>&1 || true
  fi
  rm -f "$LOG_FILE"
}
trap cleanup EXIT

command -v docker >/dev/null || fail "docker not found"
command -v python >/dev/null || fail "python not found (activate the venv)"

step "PostgreSQL: recreate scratch database ${CLEAN_DB}"
docker start "$PG_CONTAINER" >/dev/null 2>&1 || true
for _ in $(seq 1 20); do
  docker exec "$PG_CONTAINER" pg_isready -U "$PG_USER" -d postgres >/dev/null 2>&1 && break
  sleep 1
done
docker exec "$PG_CONTAINER" psql -U "$PG_USER" -d postgres -v ON_ERROR_STOP=1 -q \
  -c "DROP DATABASE IF EXISTS ${CLEAN_DB};" \
  -c "CREATE DATABASE ${CLEAN_DB};" >/dev/null
echo "ok"

step "Alembic: migrate from zero"
alembic upgrade head 2>&1 | sed 's/^/  /'

step "Schema drift: migrations vs models"
python - <<'PY'
import sys
sys.path.insert(0, ".")
from sqlalchemy import inspect
from backend.database import Base, engine
import backend.models  # noqa: F401

insp = inspect(engine)
db_tables = set(insp.get_table_names())
model_tables = set(Base.metadata.tables)

missing = sorted(model_tables - db_tables)
if missing:
    print(f"FAIL: tables missing from migrated schema: {missing}")
    sys.exit(1)

drift = []
for name in sorted(model_tables & db_tables):
    db_cols = {c["name"] for c in insp.get_columns(name)}
    model_cols = {c.name for c in Base.metadata.tables[name].columns}
    absent = model_cols - db_cols
    if absent:
        drift.append((name, sorted(absent)))
if drift:
    print("FAIL: columns missing from migrated schema:")
    for name, cols in drift:
        print(f"  {name}: {cols}")
    sys.exit(1)

print(f"ok: {len(model_tables)} tables, no missing columns")
PY

step "Boot backend with production settings on :${APP_PORT}"
SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
ZUKO_KEK="$(python -c 'import secrets, base64; print(base64.b64encode(secrets.token_bytes(32)).decode())')"
export SECRET_KEY ZUKO_KEK
export DEBUG=false
export AIRGAP_MODE=1
export SKIP_SCHEMA_CHECK=0
export ALLOWED_ORIGINS="https://localhost"
export MCE_API_BASE="$BASE"

uvicorn backend.main:app --host 127.0.0.1 --port "$APP_PORT" >"$LOG_FILE" 2>&1 &
SERVER_PID=$!

for _ in $(seq 1 45); do
  if curl -sf -m 2 "$BASE/health" >/dev/null 2>&1; then break; fi
  if ! kill -0 "$SERVER_PID" 2>/dev/null; then
    tail -40 "$LOG_FILE" >&2
    fail "backend exited during startup"
  fi
  sleep 1
done
curl -sf -m 3 "$BASE/health" >/dev/null || { tail -40 "$LOG_FILE" >&2; fail "health endpoint did not come up"; }
echo "ok"

grep -q "Service principal ready: system_mce" "$LOG_FILE" \
  || { tail -40 "$LOG_FILE" >&2; fail "system_mce principal was not provisioned"; }
echo "ok: service principal provisioned"

step "Two admins (DEBUG=false disables the self-approval shortcut)"
ZUKO_ADMIN_USER=clean_admin  ZUKO_ADMIN_PASSWORD='CleanAdmin1' python scripts/create_admin.py >/dev/null
ZUKO_ADMIN_USER=clean_admin2 ZUKO_ADMIN_PASSWORD='CleanAdmin2' python scripts/create_admin.py >/dev/null
echo "ok"

step "End-to-end mission on production settings"
BASE="$BASE" python - <<'PY'
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ["BASE"]
failures = []


def call(method, path, token=None, body=None, form=None, timeout=60):
    headers = {}
    data = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode()
            try:
                return resp.status, json.loads(raw)
            except Exception:
                return resp.status, raw[:200]
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, raw[:200]
    except Exception as e:
        return 0, {"transport": str(e)}


def check(label, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {label}" + (f"  [{detail}]" if detail else ""))
    if not cond:
        failures.append(label)


s, a = call("POST", "/auth/login", form={"username": "clean_admin", "password": "CleanAdmin1"})
s2, b = call("POST", "/auth/login", form={"username": "clean_admin2", "password": "CleanAdmin2"})
A = a.get("access_token") if isinstance(a, dict) else None
B = b.get("access_token") if isinstance(b, dict) else None
check("both admins authenticate", bool(A and B), f"{s}/{s2}")

s, v = call("POST", "/sim/vehicles", A, {"name": "Clean-1"})
vid = v.get("vehicle_id") if isinstance(v, dict) else None
check("vehicle created", s == 200, vid)
check("MAVLink bridge attached", call("GET", f"/sim/vehicles/{vid}/mavlink", A)[0] == 200)

s, m = call("POST", "/missions", A, {
    "name": "Clean Inspect", "objective": "inspect a point", "mission_type": "inspect",
    "parameters": {"target": {"x": 0, "y": 20, "z": 10}, "cruise_alt": 15,
                   "inspect_alt": 8, "hover_seconds": 2},
    "vehicle_id": vid, "use_llm": False,
})
mid = m.get("id") if isinstance(m, dict) else None
check("mission created", s == 200, m.get("state") if isinstance(m, dict) else s)
check("requester cannot self-approve", call("POST", f"/missions/{mid}/approve", A, {})[0] == 403)
check("second admin approves", call("POST", f"/missions/{mid}/approve", B, {})[0] == 200)
check("execution starts", call("POST", f"/missions/{mid}/execute", A, {})[0] == 200)

t0 = time.time()
state = None
while time.time() - t0 < 120:
    state = call("GET", f"/missions/{mid}", A)[1].get("state")
    if state in ("completed", "failed", "aborted"):
        break
    time.sleep(2)
check("mission completed", state == "completed", f"{state} in {int(time.time() - t0)}s")

s, _ = call("POST", "/missions", A, {
    "name": "Too High", "objective": "inspect", "mission_type": "inspect",
    "parameters": {"target": {"x": 0, "y": 10, "z": 500}, "cruise_alt": 500},
    "vehicle_id": vid, "use_llm": False,
})
check("PCS blocks an infeasible plan", s == 422, s)
check("audit query", call("GET", "/audit?limit=5", A)[0] == 200)
check("policies seeded", call("GET", "/policy/list", A)[0] == 200)
check("compliance runs", call("GET", "/compliance/summary", A)[0] == 200)

if failures:
    print(f"\n{len(failures)} check(s) failed")
    raise SystemExit(1)
print("\nall checks passed")
PY

step "Result"
echo "clean install verified (database ${CLEAN_DB}, port ${APP_PORT})"
if [[ "$KEEP_DB" == "1" ]]; then
  echo "database kept (KEEP_DB=1)"
fi
exit 0
