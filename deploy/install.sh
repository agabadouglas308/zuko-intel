#!/usr/bin/env bash
#
# ZukoIntel one-command installer.
#
#     cd deploy
#     ./install.sh
#
# Idempotent: safe to re-run. Refuses to proceed if .env is missing
# or the required secrets are still defaults.

set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE"

RED=$'\033[0;31m'; GREEN=$'\033[0;32m'; YELLOW=$'\033[0;33m'; NC=$'\033[0m'
ok()   { echo "${GREEN}[ok]${NC}   $*"; }
warn() { echo "${YELLOW}[warn]${NC} $*"; }
die()  { echo "${RED}[fail]${NC} $*" >&2; exit 1; }

# ---- 1. Docker installed? ----
command -v docker >/dev/null 2>&1 || die "docker not found on PATH"
docker compose version >/dev/null 2>&1 || die "docker compose plugin not available"

ok "docker found: $(docker --version)"

# ---- 2. .env present? ----
if [ ! -f .env ]; then
    if [ -f .env.example ]; then
        warn ".env not found; copying from .env.example"
        cp .env.example .env
        echo ""
        echo "  Edit deploy/.env to set POSTGRES_PASSWORD and SECRET_KEY,"
        echo "  then re-run ./install.sh"
        exit 1
    else
        die ".env missing and .env.example not found"
    fi
fi
ok ".env present"

# ---- 3. Required secrets not still defaults? ----
grep -q "CHANGE-ME-BEFORE-FIRST-BOOT" .env && \
    die ".env still contains placeholder secrets; edit before running"

# ---- 4. Build images ----
echo ""
echo "Building images (this may take several minutes on first run)…"
docker compose build --quiet
ok "images built"

# ---- 5. Bring up the stack ----
echo ""
echo "Starting services…"
docker compose up -d
ok "services started"

# ---- 6. Wait for backend health ----
echo ""
echo "Waiting for backend to become healthy…"
DEADLINE=$((SECONDS + 120))
until docker exec zukointel-backend \
        curl -fsS http://localhost:8001/health >/dev/null 2>&1; do
    if [ $SECONDS -ge $DEADLINE ]; then
        echo ""
        docker compose logs --tail=40 zukointel-backend
        die "backend did not become healthy within 120 s"
    fi
    sleep 2
done
ok "backend healthy"

# ---- 7. Run the healthcheck ----
echo ""
echo "Running first-boot health check…"
docker exec zukointel-backend python -m scripts.healthcheck || \
    die "health check failed; see output above"

echo ""
echo "${GREEN}ZukoIntel is up.${NC}"
echo "  Frontend:  http://localhost:$(grep -E '^FRONTEND_PORT=' .env | cut -d= -f2 || echo 8080)/"
echo "  Backend:   (internal only, behind nginx)"
echo "  Logs:      docker compose logs -f"
echo ""
