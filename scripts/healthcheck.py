#!/usr/bin/env python3
"""
ZukoIntel first-boot health check.

Runs inside the backend container after install. Verifies every layer
of the stack. Exits 0 on full success, non-zero on any failure.

    docker exec zukointel-backend python -m scripts.healthcheck

Reports:
    1. Postgres reachable
    2. Schema at Alembic head
    3. Backend HTTP 200 on /health
    4. Auth login succeeds (default admin)
    5. Compliance profiles verify
    6. Air-gap state matches configuration
"""
import os
import sys
import time
from typing import List, Tuple

# ---------------------------------------------------------------------------
# Tiny check framework
# ---------------------------------------------------------------------------

CHECKS: List[Tuple[str, str, bool, str]] = []


def record(name: str, detail: str, passed: bool) -> None:
    CHECKS.append((name, detail, passed, ""))


def section(title: str) -> None:
    print()
    print(f"── {title} " + "─" * max(0, 60 - len(title)))


def report() -> int:
    print()
    print("=" * 64)
    passed = sum(1 for _, _, ok, _ in CHECKS if ok)
    total = len(CHECKS)
    for name, detail, ok, _ in CHECKS:
        mark = "✓" if ok else "✗"
        colour = "\033[0;32m" if ok else "\033[0;31m"
        reset = "\033[0m"
        print(f"  {colour}[{mark}]{reset} {name:30s}  {detail}")
    print("=" * 64)
    if passed == total:
        print(f"\033[0;32mAll {total} checks passed.\033[0m")
        return 0
    print(f"\033[0;31m{total - passed} of {total} checks failed.\033[0m")
    return 1


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def check_db():
    section("Database")
    try:
        from sqlalchemy import text
        from backend.database import engine
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
        record("postgres_reachable", "connected", True)
    except Exception as e:
        record("postgres_reachable", f"{type(e).__name__}: {e}", False)
        return


def check_schema():
    section("Schema")
    try:
        from alembic.config import Config
        from alembic.script import ScriptDirectory
        from alembic.runtime.migration import MigrationContext
        from backend.database import engine

        cfg = Config("alembic.ini")
        head = ScriptDirectory.from_config(cfg).get_current_head()
        with engine.connect() as c:
            current = MigrationContext.configure(c).get_current_revision()

        if current == head:
            record("schema_at_head", f"revision {current}", True)
        else:
            record("schema_at_head", f"current={current} head={head}", False)
    except Exception as e:
        record("schema_at_head", f"{type(e).__name__}: {e}", False)


def check_backend():
    section("Backend HTTP")
    try:
        import httpx
        with httpx.Client(timeout=5.0) as c:
            r = c.get("http://localhost:8001/health")
            ok = r.status_code == 200 and r.json().get("status") == "ok"
            record("backend_health", f"HTTP {r.status_code}", ok)
    except Exception as e:
        record("backend_health", f"{type(e).__name__}: {e}", False)


def check_auth():
    section("Auth")
    try:
        import httpx
        user = os.getenv("HEALTHCHECK_USER", "admin")
        pw = os.getenv("HEALTHCHECK_PASSWORD", "admin123")
        with httpx.Client(timeout=5.0) as c:
            r = c.post(
                "http://localhost:8001/auth/login",
                data={"username": user, "password": pw},
            )
            if r.status_code == 200:
                token = r.json().get("access_token")
                record("auth_login", f"got token for {user}", bool(token))
            else:
                record("auth_login", f"HTTP {r.status_code}", False)
    except Exception as e:
        record("auth_login", f"{type(e).__name__}: {e}", False)


def check_compliance():
    section("Compliance")
    try:
        from src.compliance import verifier
        result = verifier.verify_all()
        s = result["summary"]
        ok = s["failed_claims"] == 0
        record(
            "compliance_profiles",
            f"{s['passed_claims']}/{s['total_claims']} claims pass across {s['profiles']} profiles",
            ok,
        )
    except Exception as e:
        record("compliance_profiles", f"{type(e).__name__}: {e}", False)


def check_airgap():
    section("Air-gap")
    try:
        from src.system.airgap import airgap
        expected = (os.getenv("AIRGAP_MODE") or "0").lower() in ("1", "true", "yes", "on")
        ok = airgap.enabled == expected
        detail = f"enabled={airgap.enabled} expected={expected}"
        record("airgap_state", detail, ok)
    except Exception as e:
        record("airgap_state", f"{type(e).__name__}: {e}", False)


def check_secret_key():
    section("Secrets")
    try:
        from backend.config import (
            settings,
            _DEV_SECRET_DEFAULTS,
            _MIN_PROD_SECRET_LEN,
        )
        key = settings.SECRET_KEY
        weak = key in _DEV_SECRET_DEFAULTS
        short = len(key) < _MIN_PROD_SECRET_LEN

        if settings.DEBUG:
            record(
                "secret_key",
                f"len={len(key)} weak={weak} (DEBUG=true, not enforced)",
                True,
            )
        else:
            ok = not weak and not short
            record("secret_key", f"len={len(key)} weak={weak} short={short}", ok)
    except Exception as e:
        record("secret_key", f"{type(e).__name__}: {e}", False)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    print("ZukoIntel first-boot health check")
    print(f"Started at {time.strftime('%Y-%m-%d %H:%M:%S')}")

    check_db()
    check_schema()
    check_backend()
    check_auth()
    check_compliance()
    check_airgap()
    check_secret_key()

    return report()


if __name__ == "__main__":
    sys.exit(main())
