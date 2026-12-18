"""Password hashing (bcrypt), JWT tokens and role-based access control."""
import datetime as dt

import bcrypt
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import get_db
from backend.models import User

ADMIN, PHARMACIST, STAFF = "admin", "pharmacist", "inventory_staff"
ALL_ROLES = (ADMIN, PHARMACIST, STAFF)
CLINICAL = (ADMIN, PHARMACIST)          # pharmacists + admin: sales, approvals, finance
bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def create_token(user: User) -> str:
    exp = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=settings.ACCESS_TOKEN_MINUTES)
    return jwt.encode({"sub": str(user.id), "role": user.role.name, "exp": exp},
                      settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def current_user(cred: HTTPAuthorizationCredentials = Depends(bearer), db: Session = Depends(get_db)) -> User:
    err = HTTPException(401, "Not authenticated", headers={"WWW-Authenticate": "Bearer"})
    if not cred:
        raise err
    try:
        payload = jwt.decode(cred.credentials, settings.SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
        user = db.scalar(select(User).where(User.id == int(payload["sub"])))
    except (jwt.PyJWTError, KeyError, ValueError):
        raise err
    if not user or not user.is_active:
        raise err
    return user


def require_roles(*roles: str):
    """Dependency factory: `Depends(require_roles(ADMIN, PHARMACIST))`."""
    allowed = roles or ALL_ROLES

    def dep(user: User = Depends(current_user)) -> User:
        if user.role.name not in allowed:
            raise HTTPException(403, "You do not have permission to perform this action")
        return user
    return dep
