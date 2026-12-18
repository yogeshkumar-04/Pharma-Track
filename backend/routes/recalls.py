from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.auth import ADMIN, ALL_ROLES, PHARMACIST, require_roles
from backend.database import get_db
from backend.models import AuditLog, Batch, Branch, Medicine, RecalledBatch, SaleItem, Sale, User
from backend.schemas import RecallAction, RecallIn
from backend.services import recalls as svc

router = APIRouter(prefix="/api/recalls", tags=["Recalls"])
anyone = Depends(require_roles(*ALL_ROLES))
pharm = Depends(require_roles(ADMIN, PHARMACIST))


def affected(db, rc):
    batches = db.scalars(select(Batch).where(Batch.medicine_id == rc.medicine_id, Batch.batch_number == rc.batch_number)).all()
    branches = {b.id: b.name for b in db.scalars(select(Branch))}
    sold = db.execute(select(SaleItem.quantity - SaleItem.returned_qty, Sale.invoice_number, Sale.sale_date, Sale.customer_name)
                      .join(Sale).where(SaleItem.batch_id.in_([b.id for b in batches]) if batches else False)).all() if batches else []
    return {"batches": [{"batch_id": b.id, "branch_id": b.branch_id, "branch": branches.get(b.branch_id), "on_hand": b.available_qty, "initial": b.initial_qty,
                         "status": b.status, "expiry_date": b.expiry_date.isoformat()} for b in batches],
            "units_on_hand": sum(b.available_qty for b in batches), "units_already_dispensed": int(sum(q for q, *_ in sold)),
            "dispensed_sales": [{"invoice": inv, "date": d.isoformat(sep=" "), "customer": c, "units": int(q)} for q, inv, d, c in sold][:100]}


def rc_dict(rc, db, full=False):
    d = {"id": rc.id, "medicine_id": rc.medicine_id, "medicine": rc.medicine.name, "batch_number": rc.batch_number, "reason": rc.reason, "severity": rc.severity,
         "recalled_on": rc.recalled_on.isoformat(), "status": rc.status, "notes": rc.notes}
    if full:
        d.update(affected(db, rc))
        hist = db.scalars(select(AuditLog).where(AuditLog.entity.in_(["recall", "batch"]), AuditLog.action.like("recall.%"), AuditLog.details.contains(rc.batch_number)).order_by(AuditLog.id))
        d["actions"] = [{"action": a.action, "details": a.details, "at": a.created_at.isoformat(), "user": a.user.username if a.user else None} for a in hist]
    return d


@router.get("", dependencies=[anyone])
def list_recalls(db: Session = Depends(get_db)):
    return [{**rc_dict(rc, db), "units_on_hand": affected(db, rc)["units_on_hand"]} for rc in db.scalars(select(RecalledBatch).order_by(RecalledBatch.id.desc()))]


@router.post("", status_code=201)
def register(data: RecallIn, request: Request, user: User = pharm, db: Session = Depends(get_db)):
    rec, n, units = svc.register_recall(db, user, data, ip=request.client.host if request.client else "")
    return {**rc_dict(rec, db), "batches_blocked": n, "units_blocked": units}


@router.get("/search", dependencies=[anyone])
def search(batch_number: str, db: Session = Depends(get_db)):
    rows = db.execute(select(Batch, Medicine).join(Medicine).where(Batch.batch_number.ilike(f"%{batch_number}%"))).all()
    return [{"batch_id": b.id, "medicine_id": m.id, "medicine": m.name, "batch_number": b.batch_number, "available_qty": b.available_qty, "status": b.status,
             "expiry_date": b.expiry_date.isoformat(), "branch_id": b.branch_id} for b, m in rows]


@router.get("/{rid}", dependencies=[anyone])
def detail(rid: int, db: Session = Depends(get_db)):
    rc = db.get(RecalledBatch, rid)
    if not rc: raise HTTPException(404, "Recall not found")
    return rc_dict(rc, db, full=True)


@router.post("/{rid}/close")
def close(rid: int, data: RecallAction, request: Request, user: User = pharm, db: Session = Depends(get_db)):
    rc = db.get(RecalledBatch, rid)
    if not rc: raise HTTPException(404, "Recall not found")
    if rc.status == "closed": raise HTTPException(409, "Recall already closed")
    svc.close_recall(db, user, rc, data.note, ip=request.client.host if request.client else "")
    return rc_dict(rc, db)


@router.post("/batches/{bid}/release")
def release(bid: int, data: RecallAction, request: Request, user: User = pharm, db: Session = Depends(get_db)):
    """Re-activate a batch after its recall has been closed and the stock cleared by a pharmacist."""
    b = db.get(Batch, bid)
    if not b: raise HTTPException(404, "Batch not found")
    active = db.scalar(select(RecalledBatch).where(RecalledBatch.medicine_id == b.medicine_id, RecalledBatch.batch_number == b.batch_number, RecalledBatch.status == "active"))
    if active: raise HTTPException(409, "Close the recall before releasing this batch")
    svc.release_batch(db, user, b, data.note, ip=request.client.host if request.client else "")
    return {"ok": True}
