from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import Batch, Medicine, RecalledBatch
from backend.services import audit
from backend.services.inventory import stock_lock
from backend.utils.common import today as _today


def register_recall(db: Session, user, data, ip=""):
    if not db.get(Medicine, data.medicine_id):
        raise HTTPException(404, "Medicine not found")
    exists = db.scalar(select(RecalledBatch).where(RecalledBatch.medicine_id == data.medicine_id,
                                                   RecalledBatch.batch_number == data.batch_number, RecalledBatch.status == "active"))
    if exists:
        raise HTTPException(409, "This batch already has an active recall")
    with stock_lock:
        rec = RecalledBatch(medicine_id=data.medicine_id, batch_number=data.batch_number, reason=data.reason, severity=data.severity,
                            recalled_on=data.recalled_on or _today(), registered_by=user.id, notes=data.notes)
        db.add(rec)
        db.flush()
        batches = db.scalars(select(Batch).where(Batch.medicine_id == data.medicine_id, Batch.batch_number == data.batch_number)).all()
        blocked = 0
        for b in batches:
            b.status = "recalled"
            blocked += b.available_qty
        audit.log(db, user, "recall.register", "recall", rec.id,
                  {"batch_number": data.batch_number, "batches_blocked": len(batches), "units_blocked": blocked, "reason": data.reason}, ip)
        db.commit()
    return rec, len(batches), blocked


def close_recall(db: Session, user, rec: RecalledBatch, note: str, ip=""):
    """Closing a recall never auto-releases stock: released batches must be reviewed by a pharmacist."""
    rec.status, rec.closed_at = "closed", __import__("datetime").datetime.now()
    audit.log(db, user, "recall.close", "recall", rec.id, {"note": note}, ip)
    db.commit()


def release_batch(db: Session, user, batch: Batch, note: str, ip=""):
    batch.status = "active"
    audit.log(db, user, "recall.release_batch", "batch", batch.id, {"note": note, "batch": batch.batch_number}, ip)
    db.commit()
