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
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))
    APP_NAME: str = os.getenv("APP_NAME", "ZukoIntel")
    APP_VERSION: str = os.getenv("APP_VERSION", "0.32.0")
    DEBUG: bool = os.getenv("DEBUG", "true").lower() == "true"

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

        if problems:
            msg = "\n".join(f"  - {p}" for p in problems)
            raise RuntimeError(
                "Refusing to start in production (DEBUG=false) with unsafe "
                f"configuration:\n{msg}\n"
                "Fix these in .env, or set DEBUG=true for development."
            )


settings = Settings()
