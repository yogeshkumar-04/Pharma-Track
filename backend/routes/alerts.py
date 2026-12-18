from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.auth import ADMIN, ALL_ROLES, CLINICAL, PHARMACIST, require_roles
from backend.database import get_db
from backend.models import Alert, Notification, User
from backend.services import audit
from backend.services.rules_engine import run_rules
from backend.utils.common import now
from backend.utils.serializers import alert_dict

router = APIRouter(prefix="/api", tags=["Alerts"])
anyone = Depends(require_roles(*ALL_ROLES))


@router.get("/alerts", dependencies=[anyone])
def list_alerts(status: str | None = None, severity: str | None = None, type: str | None = None, history: bool = False, limit: int = 300, db: Session = Depends(get_db)):
    q = select(Alert).order_by(Alert.id.desc()).limit(min(limit, 1000))
    if status:
        q = q.where(Alert.status == status)
    elif not history:
        q = q.where(Alert.status.in_(["active", "read"]))
    if severity: q = q.where(Alert.severity == severity)
    if type: q = q.where(Alert.alert_type == type)
    return [alert_dict(a) for a in db.scalars(q)]


@router.post("/alerts/run")
def run(user: User = Depends(require_roles(ADMIN, PHARMACIST)), db: Session = Depends(get_db)):
    res = run_rules(db)
    audit.log(db, user, "alerts.run", "alert", None, res)
    db.commit()
    return res


@router.post("/alerts/{aid}/read")
def mark_read(aid: int, db: Session = Depends(get_db), user: User = anyone):
    a = db.get(Alert, aid)
    if not a: raise HTTPException(404, "Alert not found")
    if a.status == "active":
        a.status, a.read_at = "read", now()
        db.commit()
    return alert_dict(a)


@router.post("/alerts/{aid}/resolve")
def resolve(aid: int, note: str = "", user: User = Depends(require_roles(ADMIN, PHARMACIST)), db: Session = Depends(get_db)):
    a = db.get(Alert, aid)
    if not a: raise HTTPException(404, "Alert not found")
    a.status, a.resolved_at, a.resolved_by, a.resolution_note = "resolved", now(), user.id, note[:200] or "Resolved manually"
    audit.log(db, user, "alert.resolve", "alert", a.id)
    db.commit()
    return alert_dict(a)


@router.get("/notifications", dependencies=[anyone])
def notifications(db: Session = Depends(get_db), user: User = anyone):
    q = select(Notification).where((Notification.user_id.is_(None)) | (Notification.user_id == user.id)).order_by(Notification.id.desc()).limit(30)
    return [{"id": n.id, "title": n.title, "message": n.message, "severity": n.severity, "is_read": n.is_read, "at": n.created_at.isoformat()} for n in db.scalars(q)]


@router.post("/notifications/read-all")
def read_all(db: Session = Depends(get_db), user: User = anyone):
    for n in db.scalars(select(Notification).where(Notification.is_read == False)):  # noqa: E712
        n.is_read = True
    db.commit()
    return {"ok": True}
