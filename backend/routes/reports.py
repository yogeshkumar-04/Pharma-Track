import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from backend.auth import ADMIN, ALL_ROLES, PHARMACIST, require_roles
from backend.config import settings
from backend.database import get_db
from backend.models import User
from backend.services import audit
from backend.services.reports import FINANCIAL, REPORTS, build, to_csv, to_pdf
from backend.services.settings import get_setting
from backend.utils.common import today

router = APIRouter(prefix="/api/reports", tags=["Reports"])


@router.get("")
def catalogue(user: User = Depends(require_roles(*ALL_ROLES))):
    return [{"key": k, "title": v, "financial": k in FINANCIAL} for k, v in REPORTS.items() if k not in FINANCIAL or user.role.name in (ADMIN, PHARMACIST)]


@router.get("/{name}")
def download(name: str, format: str = Query("csv", pattern="^(csv|pdf)$"), start: dt.date | None = None, end: dt.date | None = None,
             user: User = Depends(require_roles(*ALL_ROLES)), db: Session = Depends(get_db)):
    if name not in REPORTS:
        raise HTTPException(404, "Unknown report")
    if name in FINANCIAL and user.role.name not in (ADMIN, PHARMACIST):
        raise HTTPException(403, "You do not have permission to view financial reports")
    end = end or today()
    start = start or end - dt.timedelta(days=29)
    if start > end:
        raise HTTPException(422, "Start date must not be after end date")
    df = build(db, name, start, end)
    filt = f"{start} to {end}" if name in ("sales", "purchases", "profit", "stock_movements") else "current snapshot"
    title = REPORTS[name]
    content = to_csv(title, filt, df) if format == "csv" else to_pdf(title, filt, df, get_setting(db, "pharmacy")["name"])
    try:  # keep a copy in /reports
        settings.REPORTS_DIR.mkdir(exist_ok=True)
        (settings.REPORTS_DIR / f"{name}_{today():%Y%m%d}.{format}").write_bytes(content)
    except OSError:
        pass
    audit.log(db, user, "report.download", "report", None, {"report": name, "format": format})
    db.commit()
    return Response(content, media_type="text/csv" if format == "csv" else "application/pdf",
                    headers={"Content-Disposition": f"attachment; filename={name}_{today():%Y%m%d}.{format}"})
