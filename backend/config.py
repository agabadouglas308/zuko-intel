import os
from dotenv import load_dotenv

load_dotenv()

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

settings = Settings()
