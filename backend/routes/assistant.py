from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.auth import ALL_ROLES, require_roles
from backend.database import get_db
from backend.models import User
from backend.schemas import AssistantIn
from backend.services import assistant, audit

router = APIRouter(prefix="/api/assistant", tags=["AI Assistant"])


@router.post("")
def ask(data: AssistantIn, user: User = Depends(require_roles(*ALL_ROLES)), db: Session = Depends(get_db)):
    res = assistant.answer(db, data.question, user.role.name)
    audit.log(db, user, "assistant.ask", "assistant", None, {"q": data.question[:200], "source": res["source"]})
    db.commit()
    return res
