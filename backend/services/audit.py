import json

from sqlalchemy.orm import Session

from backend.models import AuditLog


def log(db: Session, user, action: str, entity: str, entity_id=None, details=None, ip: str = ""):
    """Append an audit record (caller commits so it is atomic with the business change)."""
    db.add(AuditLog(user_id=getattr(user, "id", None), action=action, entity=entity, entity_id=entity_id,
                    details=json.dumps(details, default=str) if details is not None else "", ip_address=ip or ""))
