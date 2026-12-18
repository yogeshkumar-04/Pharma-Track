from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.auth import create_token, current_user, hash_password, verify_password
from backend.database import get_db
from backend.models import AuditLog, User
from backend.schemas import LoginIn, PasswordChange, ProfileUpdate
from backend.services import audit
from backend.utils.common import now
from backend.utils.serializers import user_dict

router = APIRouter(prefix="/api/auth", tags=["Authentication"])
_DUMMY = hash_password("dummy-password-1")


@router.post("/login")
def login(data: LoginIn, request: Request, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.username == data.username))
    ok = verify_password(data.password, user.password_hash if user else _DUMMY)  # constant-time-ish: no user enumeration
    ip = request.client.host if request.client else ""
    if not user or not ok or not user.is_active:
        audit.log(db, user, "auth.login_failed", "user", user.id if user else None, {"username": data.username[:50]}, ip)
        db.commit()
        raise HTTPException(401, "Invalid username or password")
    user.last_login = now()
    audit.log(db, user, "auth.login", "user", user.id, None, ip)
    db.commit()
    return {"access_token": create_token(user), "token_type": "bearer", "user": user_dict(user)}


@router.post("/logout")
def logout(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    audit.log(db, user, "auth.logout", "user", user.id, None, request.client.host if request.client else "")
    db.commit()
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return user_dict(user)


@router.put("/me")
def update_me(data: ProfileUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if db.scalar(select(User).where(User.email == data.email, User.id != user.id)):
        raise HTTPException(409, "Email already in use")
    user.full_name, user.email = data.full_name, data.email
    audit.log(db, user, "user.profile_update", "user", user.id)
    db.commit()
    return user_dict(user)


@router.post("/change-password")
def change_password(data: PasswordChange, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(data.current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    user.password_hash = hash_password(data.new_password)
    audit.log(db, user, "auth.password_change", "user", user.id)
    db.commit()
    return {"ok": True}


@router.get("/my-activity")
def my_activity(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(AuditLog).where(AuditLog.user_id == user.id).order_by(AuditLog.id.desc()).limit(100))
    return [{"id": a.id, "action": a.action, "entity": a.entity, "entity_id": a.entity_id, "details": a.details, "at": a.created_at.isoformat()} for a in rows]
