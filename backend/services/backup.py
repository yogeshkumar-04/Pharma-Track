import sqlite3
from datetime import datetime
from pathlib import Path

from backend.config import settings
from backend.database import is_sqlite


def backup_database() -> str:
    """Consistent online backup of the SQLite file (use pg_dump for PostgreSQL)."""
    if not is_sqlite:
        raise RuntimeError("Automated backup supports SQLite only – use pg_dump for PostgreSQL.")
    src_path = Path(settings.DATABASE_URL.replace("sqlite:///", "", 1))
    settings.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    dest = settings.BACKUP_DIR / f"pharmatrack_{datetime.now():%Y%m%d_%H%M%S}.db"
    with sqlite3.connect(src_path) as src, sqlite3.connect(dest) as dst:
        src.backup(dst)
    files = sorted(settings.BACKUP_DIR.glob("pharmatrack_*.db"))
    for old in files[:-settings.BACKUP_KEEP]:
        old.unlink(missing_ok=True)
    return dest.name


def list_backups():
    return [{"name": f.name, "size_kb": round(f.stat().st_size / 1024, 1)} for f in sorted(settings.BACKUP_DIR.glob("pharmatrack_*.db"), reverse=True)]
