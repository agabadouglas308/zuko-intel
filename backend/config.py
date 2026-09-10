import os
from dotenv import load_dotenv

load_dotenv()

class Settings:
    DATABASE_URL: str = os.getenv("DATABASE_URL", "postgresql://zuko:zuko123@localhost:5432/zuko_intel")
    SECRET_KEY: str = os.getenv("SECRET_KEY", "dev-secret-key-change-me")
    ALGORITHM: str = os.getenv("ALGORITHM", "HS256")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))
    APP_NAME: str = os.getenv("APP_NAME", "ZukoIntel")
    DEBUG: bool = os.getenv("DEBUG", "true").lower() == "true"

settings = Settings()
