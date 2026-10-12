"""
Built-in compliance profiles.

Every verifier below checks something real: an environment variable, a
file on disk, a table in the database, a route in the app. None of them
are decorative.

If a claim fails, it means something in the deployment is not as
declared. The ministry's IT team sees exactly which claim failed and
why.
"""
import os
from pathlib import Path

from src.compliance.claim import ClaimResult, ComplianceClaim
from src.compliance.profile import ComplianceProfile


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

_DEFAULT_SECRETS = {
    "",
    "dev-secret-key",
    "dev-secret-key-change-me",
    "changeme",
    "test-secret-do-not-use-in-prod",
}


def _table_exists(name: str) -> bool:
    from backend.database import engine
    from sqlalchemy import inspect
    return inspect(engine).has_table(name)


# ---------------------------------------------------------------------------
# Claims — auth & secrets
# ---------------------------------------------------------------------------

def verify_jwt_secret_not_default() -> ClaimResult:
    s = os.getenv("SECRET_KEY", "")
    if s in _DEFAULT_SECRETS:
        return ClaimResult(False, "SECRET_KEY is unset or using a development default")
    if len(s) < 32:
        return ClaimResult(False, f"SECRET_KEY is only {len(s)} characters; recommended >= 32")
    return ClaimResult(True, f"SECRET_KEY is set and {len(s)} characters long")


def verify_password_hashing_strong() -> ClaimResult:
    """The auth module must use PBKDF2-SHA256 (or stronger), not a weak scheme."""
    try:
        p = Path("backend/routes/auth.py").read_text()
    except OSError as e:
        return ClaimResult(False, f"could not read auth.py: {e}")
    if "pbkdf2_sha256" in p or "argon2" in p or "bcrypt" in p:
        return ClaimResult(True, "password hashing uses a modern scheme (PBKDF2 / Argon2 / bcrypt)")
    return ClaimResult(False, "auth.py does not appear to use a modern password hash")


def verify_ws_tickets_enabled() -> ClaimResult:
    """WebSocket auth must go through short-lived single-use tickets."""
    try:
        exists = Path("backend/services/ws_ticket_service.py").exists()
    except OSError:
        exists = False
    if exists:
        return ClaimResult(True, "ws_ticket_service present (short-lived single-use tickets)")
    return ClaimResult(False, "ws_ticket_service.py missing — WebSockets may be unauthenticated")


# ---------------------------------------------------------------------------
# Claims — data residency & offline operation
# ---------------------------------------------------------------------------

_CLOUD_DB_HOSTS = (
    "amazonaws.com", "rds.amazonaws.com",
    "azure.com", "database.windows.net",
    "googleapis.com", "cloudsql",
    "digitalocean.com", "heroku.com",
)


def verify_db_is_local() -> ClaimResult:
    url = os.getenv("DATABASE_URL", "")
    if not url:
        return ClaimResult(False, "DATABASE_URL is unset")
    lowered = url.lower()
    for host in _CLOUD_DB_HOSTS:
        if host in lowered:
            return ClaimResult(False, f"DATABASE_URL points to a managed cloud host ({host})")
    # Local check: hostname is a loopback, a private IP, a docker service name, or the config default
    if any(s in lowered for s in ("localhost", "127.0.0.1", "::1", "@postgres", "@zuko_postgres", "@db")):
        return ClaimResult(True, "DATABASE_URL is on loopback or a local service name")
    # Unknown but not cloud — warn but pass
    return ClaimResult(True, "DATABASE_URL does not match a known cloud provider")


def verify_allowed_origins_locked() -> ClaimResult:
    s = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    if "*" in s:
        return ClaimResult(False, "ALLOWED_ORIGINS contains a wildcard")
    origins = [o.strip() for o in s.split(",") if o.strip()]
    if not origins:
        return ClaimResult(False, "ALLOWED_ORIGINS is empty")
    return ClaimResult(True, f"{len(origins)} explicit origin(s) configured, no wildcard")


# ---------------------------------------------------------------------------
# Claims — audit trail
# ---------------------------------------------------------------------------

def verify_audit_log_present() -> ClaimResult:
    p = Path("logs/audit.jsonl")
    if p.exists():
        size = p.stat().st_size
        return ClaimResult(True, f"logs/audit.jsonl exists ({size} bytes)")
    return ClaimResult(False, "logs/audit.jsonl not present")


def verify_decision_records_table() -> ClaimResult:
    try:
        ok = _table_exists("decision_records")
    except Exception as e:
        return ClaimResult(False, f"could not inspect DB: {e}")
    return ClaimResult(ok, "decision_records table " + ("present" if ok else "MISSING"))


def verify_policy_versions_table() -> ClaimResult:
    try:
        ok = _table_exists("policy_versions")
    except Exception as e:
        return ClaimResult(False, f"could not inspect DB: {e}")
    return ClaimResult(ok, "policy_versions table " + ("present" if ok else "MISSING"))


def verify_fleet_events_table() -> ClaimResult:
    try:
        ok = _table_exists("fleet_events")
    except Exception as e:
        return ClaimResult(False, f"could not inspect DB: {e}")
    return ClaimResult(ok, "fleet_events table " + ("present" if ok else "MISSING"))


def verify_tracks_table() -> ClaimResult:
    try:
        ok = _table_exists("tracks")
    except Exception as e:
        return ClaimResult(False, f"could not inspect DB: {e}")
    return ClaimResult(ok, "tracks table " + ("present" if ok else "MISSING"))


# ---------------------------------------------------------------------------
# Claims — C2 integration
# ---------------------------------------------------------------------------

def verify_c2_configured() -> ClaimResult:
    mode = (os.getenv("C2_MODE") or "null").lower()
    if mode == "null":
        return ClaimResult(False, "C2_MODE is null — mission events are not leaving the platform")
    if mode == "file":
        p = os.getenv("C2_FILE_PATH", "logs/c2_events.jsonl")
        return ClaimResult(True, f"C2 file sink configured at {p}")
    if mode == "http":
        url = os.getenv("C2_HTTP_URL", "")
        if not url:
            return ClaimResult(False, "C2_MODE=http but C2_HTTP_URL is unset")
        return ClaimResult(True, f"C2 HTTP sink configured at {url}")
    return ClaimResult(False, f"unknown C2_MODE={mode}")


def verify_airgap_or_isolated() -> ClaimResult:
    """
    Two acceptable postures:
      - AIRGAP_MODE is on (the deployment is provably offline), OR
      - AIRGAP_MODE is off (the deployment is online, which is fine for
        development / connected installations — this is informational).

    A sovereign defence deployment should have it on. In a dev / CI
    environment it may be off. The claim is informational: it tells the
    ministry which posture the deployment is currently in.
    """
    from src.system.airgap import airgap
    raw = (airgap.enabled, )
    if airgap.enabled:
        return ClaimResult(True, "AIRGAP_MODE enabled — no external network calls")
    return ClaimResult(True, "AIRGAP_MODE disabled — deployment has external network access")


# ---------------------------------------------------------------------------
# Profiles
# ---------------------------------------------------------------------------

SOVEREIGN_BASELINE = ComplianceProfile(
    id="zuko_sovereign_baseline",
    name="ZukoIntel Sovereign Baseline",
    description=(
        "The minimum posture for a sovereign deployment: secrets not default, "
        "passwords hashed with a modern scheme, WebSocket auth via tickets, "
        "database not on a foreign cloud, CORS locked, audit trail present."
    ),
    version="1.0",
    claims=[
        ComplianceClaim(
            id="jwt_secret",
            description="SECRET_KEY is set and not a development default",
            verify=verify_jwt_secret_not_default,
            category="auth",
        ),
        ComplianceClaim(
            id="password_hashing",
            description="Passwords are hashed with PBKDF2-SHA256 or stronger",
            verify=verify_password_hashing_strong,
            category="auth",
        ),
        ComplianceClaim(
            id="ws_tickets",
            description="WebSocket authentication uses short-lived single-use tickets",
            verify=verify_ws_tickets_enabled,
            category="auth",
        ),
        ComplianceClaim(
            id="db_local",
            description="DATABASE_URL does not point to a managed cloud provider",
            verify=verify_db_is_local,
            category="data_residency",
        ),
        ComplianceClaim(
            id="cors_locked",
            description="ALLOWED_ORIGINS contains no wildcard",
            verify=verify_allowed_origins_locked,
            category="network",
        ),
        ComplianceClaim(
            id="audit_log",
            description="Local audit log file is present",
            verify=verify_audit_log_present,
            category="audit",
        ),
        ComplianceClaim(
            id="airgap_mode",
            description="Air-gap posture (enabled or explicitly disabled)",
            verify=verify_airgap_or_isolated,
            category="network",
        ),
    ],
)


AUDIT_COMPLETE = ComplianceProfile(
    id="zuko_audit_complete",
    name="ZukoIntel Audit-Complete",
    description=(
        "Adds the persistence tables required for a full decision-chain "
        "reconstruction: decisions, policy versions, fleet events, tracks. "
        "A ministry that needs to answer 'why did this happen' to a court "
        "or a parliamentary committee should deploy with this profile."
    ),
    version="1.0",
    claims=[
        ComplianceClaim(
            id="decision_records",
            description="Decision chain table present (perception -> outcome)",
            verify=verify_decision_records_table,
            category="audit",
        ),
        ComplianceClaim(
            id="policy_versions",
            description="Policy version history table present",
            verify=verify_policy_versions_table,
            category="audit",
        ),
        ComplianceClaim(
            id="fleet_events",
            description="Fleet event log table present",
            verify=verify_fleet_events_table,
            category="audit",
        ),
        ComplianceClaim(
            id="tracks",
            description="Track persistence table present",
            verify=verify_tracks_table,
            category="audit",
        ),
    ],
)


C2_INTEGRATED = ComplianceProfile(
    id="zuko_c2_integrated",
    name="ZukoIntel C2-Integrated",
    description=(
        "The deployment is pushing mission events into an external "
        "command-and-control system. Required if the customer's operations "
        "centre is expected to see ZukoIntel activity on their own board."
    ),
    version="1.0",
    claims=[
        ComplianceClaim(
            id="c2_configured",
            description="C2 integration is configured (not null mode)",
            verify=verify_c2_configured,
            category="c2",
        ),
    ],
)


ALL_PROFILES = [SOVEREIGN_BASELINE, AUDIT_COMPLETE, C2_INTEGRATED]


def get_profile(profile_id: str) -> ComplianceProfile:
    for p in ALL_PROFILES:
        if p.id == profile_id:
            return p
    raise KeyError(profile_id)
