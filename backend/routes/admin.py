from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.auth import ADMIN, ALL_ROLES, hash_password, require_roles
from backend.database import get_db
from backend.models import AuditLog, Branch, Role, User
from backend.schemas import BranchIn, SettingIn, UserCreate, UserUpdate
from backend.services import audit
from backend.services.backup import backup_database, list_backups
from backend.services.settings import DEFAULTS, get_setting, set_setting
from backend.utils.serializers import user_dict

router = APIRouter(prefix="/api", tags=["Administration"])
admin_only = Depends(require_roles(ADMIN))


@router.get("/users", dependencies=[admin_only])
def list_users(db: Session = Depends(get_db)):
    return [user_dict(u) for u in db.scalars(select(User).order_by(User.id))]


@router.post("/users", status_code=201)
def create_user(data: UserCreate, request: Request, admin: User = admin_only, db: Session = Depends(get_db)):
    if db.scalar(select(User).where((User.username == data.username) | (User.email == data.email))):
        raise HTTPException(409, "Username or email already exists")
    role = db.scalar(select(Role).where(Role.name == data.role))
    u = User(username=data.username, full_name=data.full_name, email=data.email, password_hash=hash_password(data.password), role_id=role.id, branch_id=data.branch_id)
    db.add(u)
    db.flush()
    audit.log(db, admin, "user.create", "user", u.id, {"username": u.username, "role": data.role}, request.client.host if request.client else "")
    db.commit()
    return user_dict(u)


@router.put("/users/{uid}")
def update_user(uid: int, data: UserUpdate, request: Request, admin: User = admin_only, db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404, "User not found")
    if u.id == admin.id and (data.is_active is False or (data.role and data.role != ADMIN)):
        raise HTTPException(422, "You cannot deactivate or demote your own account")
    if data.full_name: u.full_name = data.full_name
    if data.email: u.email = data.email
    if data.role: u.role_id = db.scalar(select(Role.id).where(Role.name == data.role))
    if data.is_active is not None: u.is_active = data.is_active
    if data.new_password: u.password_hash = hash_password(data.new_password)
    audit.log(db, admin, "user.update", "user", u.id, {"fields": [k for k, v in data.model_dump().items() if v not in (None, "")]}, request.client.host if request.client else "")
    db.commit()
    return user_dict(u)


@router.get("/audit-logs", dependencies=[admin_only])
def audit_logs(user_id: int | None = None, action: str | None = None, limit: int = 200, db: Session = Depends(get_db)):
    q = select(AuditLog).order_by(AuditLog.id.desc()).limit(min(limit, 1000))
    if user_id: q = q.where(AuditLog.user_id == user_id)
    if action: q = q.where(AuditLog.action.like(f"{action}%"))
    return [{"id": a.id, "user": a.user.username if a.user else None, "action": a.action, "entity": a.entity, "entity_id": a.entity_id,
             "details": a.details, "ip": a.ip_address, "at": a.created_at.isoformat()} for a in db.scalars(q)]


@router.get("/settings/{key}", dependencies=[Depends(require_roles(*ALL_ROLES))])
def read_setting(key: str, db: Session = Depends(get_db)):
    if key not in DEFAULTS:
        raise HTTPException(404, "Unknown setting")
    return get_setting(db, key)


@router.put("/settings/{key}")
def write_setting(key: str, data: SettingIn, request: Request, admin: User = admin_only, db: Session = Depends(get_db)):
    if key not in DEFAULTS:
        raise HTTPException(404, "Unknown setting")
    if key == "rules":
        er = data.value.get("expiry_rules", {})
        merged = {**DEFAULTS["rules"]["expiry_rules"], **er}
        if not (0 < merged["critical_days"] < merged["warning_days"] < merged["upcoming_days"]):
            raise HTTPException(422, "Expiry thresholds must satisfy 0 < critical < warning < upcoming")
    for k in ("supplier_score_weights", "ptis_weights"):
        if key == k and any((not isinstance(v, (int, float))) or v < 0 for v in data.value.values()):
            raise HTTPException(422, "Weights must be non-negative numbers")
    val = set_setting(db, key, data.value)
    audit.log(db, admin, "settings.update", "setting", None, {"key": key}, request.client.host if request.client else "")
    db.commit()
    return val


@router.get("/branches", dependencies=[Depends(require_roles(*ALL_ROLES))])
def branches(db: Session = Depends(get_db)):
    return [{"id": b.id, "name": b.name, "code": b.code, "address": b.address, "is_active": b.is_active} for b in db.scalars(select(Branch).order_by(Branch.id))]


@router.post("/branches", status_code=201)
def add_branch(data: BranchIn, admin: User = admin_only, db: Session = Depends(get_db)):
    if db.scalar(select(Branch).where(Branch.code == data.code)):
        raise HTTPException(409, "Branch code already exists")
    b = Branch(**data.model_dump())
    db.add(b); db.flush()
    audit.log(db, admin, "branch.create", "branch", b.id, {"code": b.code})
    db.commit()
    return {"id": b.id, "name": b.name, "code": b.code}


@router.get("/backups", dependencies=[admin_only])
def backups():
    return list_backups()


@router.post("/backups")
def make_backup(admin: User = admin_only, db: Session = Depends(get_db)):
    try:
        name = backup_database()
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    audit.log(db, admin, "backup.create", "database", None, {"file": name})
    db.commit()
    return {"file": name}
