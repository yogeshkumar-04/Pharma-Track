"""Central configuration – every secret/setting comes from environment variables (.env)."""
import logging
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
log = logging.getLogger("pharmatrack")


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


class Settings:
    def __init__(self) -> None:
        self.BASE_DIR = BASE_DIR
        url = os.getenv("DATABASE_URL") or f"sqlite:///{BASE_DIR / 'data' / 'pharmatrack.db'}"
        if url.startswith("sqlite:///./"):  # make relative sqlite paths project-relative
            url = f"sqlite:///{BASE_DIR / url[len('sqlite:///./'):]}"
        self.DATABASE_URL = url
        key = os.getenv("SECRET_KEY")
        if not key:
            key = secrets.token_urlsafe(48)
            log.warning("SECRET_KEY is not set: using an ephemeral key, logins reset on restart.")
        self.SECRET_KEY = key
        self.JWT_ALGORITHM = "HS256"
        self.ACCESS_TOKEN_MINUTES = int(os.getenv("ACCESS_TOKEN_MINUTES", "480"))
        self.CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000").split(",") if o.strip()]
        self.ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
        self.ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@example.com")
        self.ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
        self.ENABLE_SCHEDULER = _bool("ENABLE_SCHEDULER", True)
        self.ALERT_INTERVAL_MINUTES = int(os.getenv("ALERT_INTERVAL_MINUTES", "60"))
        self.AUTO_MIGRATE = _bool("AUTO_MIGRATE", True)
        bdir = Path(os.getenv("BACKUP_DIR", "./backups"))
        self.BACKUP_DIR = bdir if bdir.is_absolute() else BASE_DIR / bdir
        self.BACKUP_KEEP = int(os.getenv("BACKUP_KEEP", "14"))
        self.REPORTS_DIR = BASE_DIR / "reports"
        self.ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
        self.ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")


settings = Settings()
