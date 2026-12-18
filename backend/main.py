"""PharmaTrack API + static frontend.  Run:  uvicorn backend.main:app --reload"""
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from backend.auth import hash_password
from backend.config import settings, BASE_DIR
from backend.database import Base, SessionLocal, engine
from backend.models import Branch, Role, User
from backend.routes import admin, alerts, analytics, assistant, auth, batches, medicines, purchases, recalls, reports, sales, suppliers

log = logging.getLogger("pharmatrack")
logging.basicConfig(level=logging.INFO)

ROLES = {"admin": "Full access incl. users, settings, audit log",
         "pharmacist": "Sales, approvals, recalls, analytics and reports",
         "inventory_staff": "Inventory, batches, suppliers, purchase receiving"}


def init_db():
    if settings.AUTO_MIGRATE:
        from alembic import command
        from alembic.config import Config
        cfg = Config(str(BASE_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BASE_DIR / "migrations"))
        command.upgrade(cfg, "head")
    else:
        Base.metadata.create_all(engine)


def bootstrap():
    """Create roles, the default branch and the first admin (password from env or random, printed once)."""
    with SessionLocal() as db:
        for name, desc in ROLES.items():
            if not db.scalar(select(Role).where(Role.name == name)):
                db.add(Role(name=name, description=desc))
        if not db.scalar(select(Branch)):
            db.add(Branch(name="Main Branch", code="MAIN"))
        db.commit()
        if not db.scalar(select(User)):
            pw = settings.ADMIN_PASSWORD or secrets.token_urlsafe(12) + "9a"
            role = db.scalar(select(Role).where(Role.name == "admin"))
            db.add(User(username=settings.ADMIN_USERNAME, full_name="Administrator", email=settings.ADMIN_EMAIL, password_hash=hash_password(pw), role_id=role.id))
            db.commit()
            if not settings.ADMIN_PASSWORD:
                print("=" * 64 + f"\n  First-run admin created.\n  Username: {settings.ADMIN_USERNAME}\n  Password: {pw}\n  (shown once – change it after logging in)\n" + "=" * 64)


def _job_rules():
    from backend.services.rules_engine import run_rules
    with SessionLocal() as db:
        log.info("Scheduled rule run: %s", run_rules(db))


def _job_daily():
    from backend.analytics.scoring import save_snapshot
    from backend.services.backup import backup_database
    with SessionLocal() as db:
        save_snapshot(db)
        db.commit()
    try:
        log.info("Backup created: %s", backup_database())
    except Exception as e:  # noqa: BLE001
        log.warning("Backup skipped: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    bootstrap()
    sched = None
    if settings.ENABLE_SCHEDULER:
        from apscheduler.schedulers.background import BackgroundScheduler
        sched = BackgroundScheduler(timezone="UTC")
        sched.add_job(_job_rules, "interval", minutes=settings.ALERT_INTERVAL_MINUTES, id="rules", next_run_time=None, coalesce=True, max_instances=1)
        sched.add_job(_job_daily, "cron", hour=21, minute=30, id="daily", coalesce=True)  # ~03:00 IST
        sched.start()
        # first rule run shortly after startup
        sched.add_job(_job_rules, "date", id="rules_boot")
    yield
    if sched:
        sched.shutdown(wait=False)


app = FastAPI(title="PharmaTrack API", version="1.0.0", lifespan=lifespan,
              description="Smart Pharmacy Inventory, Expiry Risk Alert & Supplier Restock Analyzer. Click 'Authorize' and paste a JWT from POST /api/auth/login.")
app.add_middleware(CORSMiddleware, allow_origins=settings.CORS_ORIGINS, allow_credentials=False, allow_methods=["*"], allow_headers=["*"])
FRONTEND = BASE_DIR / "frontend"

CSP = ("default-src 'self'; script-src 'self' https://cdn.jsdelivr.net https://unpkg.com; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    if not request.url.path.startswith(("/docs", "/redoc", "/openapi")):
        resp.headers["Content-Security-Policy"] = CSP
    resp.headers.update({"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "same-origin",
                         "Permissions-Policy": "camera=(self)"})
    if request.url.path.startswith("/api"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("Unhandled error on %s", request.url.path)
    return JSONResponse({"detail": "Internal server error"}, status_code=500)


for r in (auth, admin, medicines, batches, suppliers, purchases, sales, alerts, recalls, analytics, reports, assistant):
    app.include_router(r.router)


@app.get("/api/health", tags=["System"])
def health():
    return {"status": "ok"}


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(FRONTEND / "favicon.svg", media_type="image/svg+xml")


if FRONTEND.exists():
    app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
