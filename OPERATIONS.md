# ZukoIntel — Operations Guide

This document covers day-to-day operation of the ZukoIntel platform:
startup, shutdown, verification, backups, and troubleshooting.

---

## Startup

ZukoIntel runs in three processes: PostgreSQL, the FastAPI backend, and
the React frontend.

### Terminal 1 — PostgreSQL

    docker start zuko_postgres

If the container does not exist:

    cd ~/zuko_intel
    docker-compose up -d

Verify:

    docker ps --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}" | grep postgres

Expected:

    zuko_postgres   Up X seconds (healthy)   0.0.0.0:5432->5432/tcp

Confirm the DB is reachable:

    docker exec -it zuko_postgres psql -U zuko -d zuko_intel -c "SELECT 1"

### Terminal 2 — Backend

    cd ~/zuko_intel
    source venv312/bin/activate
    ./run_backend.sh

Wait for:

    [startup] Rehydrated N vehicles from DB
    [startup] Recovered N orphaned missions
    INFO:     Application startup complete.
    INFO:     Uvicorn running on http://0.0.0.0:8001

### Terminal 3 — Frontend

    cd ~/zuko_intel/frontend
    npm run dev

Wait for:

    VITE vX.X.X  ready in XXX ms
    ➜  Local:   http://localhost:5173/

### Single-worker requirement

Run exactly **one** backend worker. The MCE keeps mission leases, the
pause/abort flags, the running-mission registry and the fleet registry in
process memory. Starting uvicorn with `--workers N` (N > 1) would let two
workers lease the same airframe, split WebSocket subscribers across
processes, and make pause/abort reach only the worker that received the
request. Scale vertically, or introduce a shared lease/broker before
changing this. `run_backend.sh`, the systemd unit and both deployment
compose files all start a single worker.

### Browser

Open http://localhost:5173

Login:

    Username: admin
    Password: admin123

---

## Shutdown

- Backend: press Ctrl+C in Terminal 2.
- Frontend: press Ctrl+C in Terminal 3.
- PostgreSQL: docker stop zuko_postgres (optional; it idles at ~30 MB).

Data persists in the Docker volume, so users, missions, and vehicles
survive restarts.

---

## Health Verification

Run these checks any time you suspect the platform is unhealthy.

    # Is PostgreSQL publishing port 5432?
    docker ps --format "{{.Names}} {{.Ports}}" | grep postgres

    # Is the backend alive?
    curl -s http://localhost:8001/health

    # Is the frontend serving?
    curl -s -o /dev/null -w "%{http_code}\n" http://localhost:5173

    # Full auth round-trip?
    TOKEN=$(curl -s -X POST http://localhost:8001/auth/login \
      -H "Content-Type: application/x-www-form-urlencoded" \
      -d "username=admin&password=admin123" \
      | python3 -c "import sys,json;print(json.load(sys.stdin)['access_token'])")
    echo "Token: ${TOKEN:0:20}..."

All four should succeed.

---

## Auto-Start on Boot

To make Docker start PostgreSQL whenever the machine boots:

    docker update --restart unless-stopped zuko_postgres

To make the backend start automatically, create a systemd user service
at ~/.config/systemd/user/zukointel-backend.service:

    [Unit]
    Description=ZukoIntel Backend
    After=docker.service

    [Service]
    WorkingDirectory=%h/zuko_intel
    ExecStart=%h/zuko_intel/venv312/bin/uvicorn backend.main:app --host 0.0.0.0 --port 8001
    Restart=on-failure

    [Install]
    WantedBy=default.target

Enable and start:

    systemctl --user daemon-reload
    systemctl --user enable zukointel-backend
    systemctl --user start zukointel-backend

Check status:

    systemctl --user status zukointel-backend

---

## Database Backup

The PostgreSQL data lives in a Docker volume. To back it up:

    docker exec zuko_postgres pg_dump -U zuko zuko_intel > backup_$(date +%Y%m%d_%H%M%S).sql

To restore from a backup:

    cat backup_YYYYMMDD_HHMMSS.sql | docker exec -i zuko_postgres psql -U zuko zuko_intel

Schedule backups with cron:

    crontab -e

Add:

    0 3 * * * docker exec zuko_postgres pg_dump -U zuko zuko_intel > /home/YOUR_USER/backups/zuko_$(date +\%Y\%m\%d).sql

---

## Logs

### Backend

The backend writes to stdout. It also writes structured audit entries
to logs/audit.jsonl.

    tail -f ~/zuko_intel/logs/audit.jsonl

### Database

    docker logs zuko_postgres

### Frontend

Vite prints to its terminal. Browser console is the primary frontend
debug surface (F12).

---

## Migrations

ZukoIntel uses Alembic for schema migrations.

Apply pending migrations:

    cd ~/zuko_intel
    source venv312/bin/activate
    ./scripts/migrate.sh

Create a new migration after editing backend/models.py:

    ./scripts/new_migration.sh "describe_your_change"

Downgrade one revision (use with care):

    ./scripts/downgrade.sh

Check the current revision:

    alembic current

View the full history:

    alembic history

---

## Testing

Run the full test suite:

    cd ~/zuko_intel
    source venv312/bin/activate
    pytest -q

Expected: 258 passed.

Run just the integration tests:

    pytest tests/test_integration_*.py -q

Run just the pure-function tests:

    pytest tests/test_htn_planner.py tests/test_pcs.py \
           tests/test_failsafe.py tests/test_allocation.py -q

---

## CI/CD

Every push to main triggers a GitHub Actions workflow at
https://github.com/agabadouglas308/zuko-intel/actions

Two jobs run:

1. Backend tests (Python 3.12)
   - Installs requirements.
   - Compiles all Python sources.
   - Runs pytest with SQLite and dummy secrets.

2. Frontend type-check (Node 20)
   - Installs dependencies via npm ci.
   - Runs npx tsc --noEmit.
   - Runs npm run build.

Both must pass before merging any PR.

---

## Common Failures and Fixes

### Backend: connection refused on 5432

PostgreSQL is not running, or the native Fedora PostgreSQL is hogging
the port.

    sudo systemctl stop postgresql 2>/dev/null || true
    sudo kill -9 $(sudo lsof -t -i :5432) 2>/dev/null || true
    docker start zuko_postgres

### Backend: password authentication failed for user "zuko"

The native PostgreSQL is running with a different user. Same fix as
above.

### Backend: Address already in use on 8001

An old backend is still running.

    sudo kill -9 $(sudo lsof -t -i :8001)
    cd ~/zuko_intel && ./run_backend.sh

### Frontend: Vite picks port 5174

An old Vite process is running.

    sudo kill -9 $(sudo lsof -t -i :5173)
    cd ~/zuko_intel/frontend && npm run dev

### Frontend: ws proxy error ECONNRESET

The backend is down. Check Terminal 2.

### pytest: command not found

Wrong virtual environment. The prompt should show (venv312), not
(venv).

    deactivate 2>/dev/null || true
    cd ~/zuko_intel && source venv312/bin/activate

### Weather fetch failed — using cached/fallback

Cosmetic. The network is briefly unavailable. The platform continues
working with cached weather data. No action required.

### Mission stuck in executing after backend restart

The recovery service should mark it failed on startup. If not:

    # Check the mission state
    docker exec -it zuko_postgres psql -U zuko -d zuko_intel \
      -c "SELECT id, state, last_heartbeat FROM missions_v2 ORDER BY created_at DESC LIMIT 5;"

    # Manually fail stale missions
    docker exec -it zuko_postgres psql -U zuko -d zuko_intel \
      -c "UPDATE missions_v2 SET state='failed', error_message='Manual recovery' WHERE state='executing' AND last_heartbeat < NOW() - INTERVAL '5 minutes';"

### Vehicle not visible in QGroundControl

The bridge is not bound to a UDP port, or QGC is not sending its own
heartbeat.

    sudo ss -ulnp | grep 14550

If nothing prints, restart the backend and re-create the vehicle.

### Rate limit exceeded (429)

The general endpoint rate limiter is per-user, per-category:

    missions: 600/min
    sim:      600/min
    sandbox:  60/min
    agent:    30/min
    default:  600/min

If you are hitting these limits, you are polling too aggressively.
Reduce frontend polling intervals, or raise the limits in
backend/services/endpoint_rate_limiter.py.

### Login locked out (429 on /auth/login)

The login rate limiter locks an account after 5 failed attempts within
5 minutes. Wait 15 minutes, or restart the backend to clear the
in-memory state.

---

## Secrets and Configuration

Configuration lives in .env at the project root. It is gitignored and
must never be committed. Required keys:

    DATABASE_URL=postgresql+psycopg://zuko:zuko123@localhost:5432/zuko_intel
    SECRET_KEY=<long-random-string>
    ALGORITHM=HS256
    ACCESS_TOKEN_EXPIRE_MINUTES=30
    APP_NAME=ZukoIntel
    DEBUG=true
    GROQ_API_KEY=<your-groq-key>
    GROQ_MODEL=mixtral-8x7b-32768
    ALLOWED_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
    SIM_ORIGIN_LAT=51.5074
    SIM_ORIGIN_LNG=-0.1278
    SIM_ORIGIN_ALT_MSL=0.0
    BYPASS_LOW_RISK_APPROVAL=0
    SKIP_SCHEMA_CHECK=1

Rotate SECRET_KEY periodically. Rotating it invalidates all existing
JWTs (users must log in again).

Never expose .env to the frontend or to any external service.

---

## Emergency Procedures

### Immediately stop all autonomous activity

    # 1. Abort all running missions via the API
    TOKEN=$(curl -s -X POST http://localhost:8001/auth/login \
      -H "Content-Type: application/x-www-form-urlencoded" \
      -d "username=admin&password=admin123" \
      | python3 -c "import sys,json;print(json.load(sys.stdin)['access_token'])")

    for MID in $(curl -s http://localhost:8001/missions -H "Authorization: Bearer $TOKEN" \
      | python3 -c "import sys,json;[print(m['id']) for m in json.load(sys.stdin) if m['state']=='executing']"); do
      curl -s -X POST http://localhost:8001/missions/$MID/abort \
        -H "Authorization: Bearer $TOKEN"
    done

    # 2. Kill the backend
    sudo kill -9 $(sudo lsof -t -i :8001)

### Full platform shutdown

    sudo kill -9 $(sudo lsof -t -i :8001) 2>/dev/null || true
    sudo kill -9 $(sudo lsof -t -i :5173) 2>/dev/null || true
    docker stop zuko_postgres

---

## Support and Escalation

- GitHub Issues: https://github.com/agabadouglas308/zuko-intel/issues
- Check the audit log for forensic details: logs/audit.jsonl
- For protocol-level debugging: enable DEBUG=true in .env and restart


## TLS Certificates

ZukoIntel enforces HTTPS (TLS 1.2+) for all traffic. In production, the `deploy/certs/` folder must contain `server.crt` and `server.key` matching the deployment's domain name.

### Provisioning (Production)
For a sovereign or defense deployment, obtain the certificates from your government's internal Certificate Authority (CA).
Place them in `deploy/certs/server.crt` and `deploy/certs/server.key`.

### Local Development
If you are just testing the production deploy stack locally, generate a self-signed certificate:
`./scripts/generate_dev_certs.sh`

Note: Browsers will display a "Not Secure" or "Potential Security Risk" warning for self-signed certificates. This is expected.
