import os
from dotenv import load_dotenv

load_dotenv()

# Known-weak SECRET_KEY values. If any of these are present when
# DEBUG=false, startup is refused.
_DEV_SECRET_DEFAULTS = {
    "",
    "dev-secret-key",
    "dev-secret-key-change-me",
    "changeme",
    "test-secret-do-not-use-in-prod",
}

# Minimum length for HS256 keys in production.
_MIN_PROD_SECRET_LEN = 32


class Settings:
    DATABASE_URL: str = os.getenv("DATABASE_URL", "postgresql://zuko:zuko123@localhost:5432/zuko_intel")
    SECRET_KEY: str = os.getenv("SECRET_KEY", "dev-secret-key-change-me")
    ALGORITHM: str = os.getenv("ALGORITHM", "HS256")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "480"))
    APP_NAME: str = os.getenv("APP_NAME", "ZukoIntel")
    APP_VERSION: str = os.getenv("APP_VERSION", "0.33.0")
    DEBUG: bool = os.getenv("DEBUG", "false").lower() == "true"
    SANDBOX_ENABLED: bool = os.getenv("SANDBOX_ENABLED", "false").lower() in ("1", "true", "yes")

    # Base URL for the MCE's internal vehicle API calls. Defaults to the
    # development port; override when the backend runs elsewhere.
    MCE_API_BASE: str = os.getenv("MCE_API_BASE", "http://127.0.0.1:8001")

    # Signatures required for a tier-6 mission. Development default is 1
    # (the single commander account); set 2+ to restore dual control for a
    # customer deployment without a code change.
    TIER6_REQUIRED_SIGNATURES: int = int(os.getenv("TIER6_REQUIRED_SIGNATURES", "1"))

    # Vehicle-level battery gate. Below this, the vehicle is not accepted
    # for any mission — recharge or swap first. 40% is defence-grade:
    # ~20% for a routine sortie plus ~20% reserve for weather, comms loss,
    # or mission changes. Higher than DJI's 25% consumer default because
    # a defense mission has real consequences when it goes wrong.
    VEHICLE_MIN_BATTERY_PCT: float = float(
        os.getenv("VEHICLE_MIN_BATTERY_PCT", "40.0")
    )

    # Per-mission reserve, applied on top of the mission's energy budget.
    # 25% matches civil aviation VFR practice and is a 5-point increase
    # over the previous 20% default — the extra 5% absorbs the difference
    # between planned and actual RTL distance in windy conditions.
    MISSION_MIN_BATTERY_RESERVE_PCT: float = float(
        os.getenv("MISSION_MIN_BATTERY_RESERVE_PCT", "25.0")
    )

    # Reactive responses within a policy's standing authority may be
    # auto-approved instead of waiting for a human. Off by default.
    # Enabling it also activates the policy's standing-authority ceiling
    # for proposals (standing_authorization_active); the ceiling alone is
    # a declaration, not a licence to fly without a human.
    AUTO_APPROVE_WITHIN_STANDING_AUTHORITY: bool = (
        os.getenv("AUTO_APPROVE_WITHIN_STANDING_AUTHORITY", "false").lower()
        in ("1", "true", "yes")
    )

    # Simulation geographic origin
    SIM_ORIGIN_LAT: float = float(os.getenv("SIM_ORIGIN_LAT", "51.5074"))
    SIM_ORIGIN_LNG: float = float(os.getenv("SIM_ORIGIN_LNG", "-0.1278"))
    SIM_ORIGIN_ALT_MSL: float = float(os.getenv("SIM_ORIGIN_ALT_MSL", "0.0"))

    # CORS — comma-separated list of allowed origins
    ALLOWED_ORIGINS: str = os.getenv(
        "ALLOWED_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173"
    )

    def validate_for_production(self) -> None:
        """
        Refuse to boot in production with unsafe settings.

        Called from backend/main.py right after the FastAPI app is
        constructed. No-op when DEBUG=true, so tests and local
        development continue to work with weak defaults.
        """
        if self.DEBUG:
            return

        problems = []

        if self.SECRET_KEY in _DEV_SECRET_DEFAULTS:
            problems.append(
                "SECRET_KEY is a development default. Generate one with: "
                "python3 -c 'import secrets; print(secrets.token_urlsafe(48))'"
            )
        elif len(self.SECRET_KEY) < _MIN_PROD_SECRET_LEN:
            problems.append(
                f"SECRET_KEY is only {len(self.SECRET_KEY)} characters; "
                f"use at least {_MIN_PROD_SECRET_LEN} for HS256."
            )

        if "*" in self.ALLOWED_ORIGINS:
            problems.append(
                "ALLOWED_ORIGINS contains a wildcard. Set explicit origins."
            )
        insecure_origins = [
            origin.strip() for origin in self.ALLOWED_ORIGINS.split(",")
            if origin.strip().startswith("http://")
            and "localhost" not in origin.strip()
            and "127.0.0.1" not in origin.strip()
        ]
        if insecure_origins:
            problems.append("Non-local ALLOWED_ORIGINS must use HTTPS.")

        kek = os.getenv("ZUKO_KEK", "")
        if not kek:
            problems.append("ZUKO_KEK is required in production for stored MFA/SSO secrets.")
        else:
            import base64
            try:
                if len(base64.b64decode(kek, validate=True)) != 32:
                    raise ValueError("wrong decoded key length")
            except Exception:
                problems.append("ZUKO_KEK must be valid base64 encoding of exactly 32 bytes.")

        if (
            os.getenv("AIRGAP_MODE", "0").lower() not in ("1", "true", "yes")
            and os.getenv("ALLOW_EXTERNAL_INTEGRATIONS", "false").lower()
            not in ("1", "true", "yes")
        ):
            problems.append(
                "External integrations are disabled by default. Set AIRGAP_MODE=1, "
                "or explicitly set ALLOW_EXTERNAL_INTEGRATIONS=true after review."
            )

        if os.getenv("SKIP_SCHEMA_CHECK", "1").lower() in ("1", "true", "yes"):
            problems.append("SKIP_SCHEMA_CHECK must be disabled in production.")

        if problems:
            msg = "\n".join(f"  - {p}" for p in problems)
            raise RuntimeError(
                "Refusing to start in production (DEBUG=false) with unsafe "
                f"configuration:\n{msg}\n"
                "Fix these in .env, or set DEBUG=true for development."
            )


settings = Settings()
