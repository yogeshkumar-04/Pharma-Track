import io

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.auth import ADMIN, ALL_ROLES, CLINICAL, require_roles
from backend.database import get_db
from backend.models import Batch, Medicine, StockMovement, Supplier, User
from backend.schemas import AdjustIn, BatchIn, BatchUpdate, ReasonIn
from backend.services import audit, sales as sales_svc
from backend.services.inventory import (active_recall_keys, add_movement, check_recalled_on_receipt, classify_expiry, stock_lock, sync_branch_inventory)
from backend.services.settings import expiry_thresholds
from backend.utils.common import today
from backend.utils.serializers import batch_dict

router = APIRouter(prefix="/api/batches", tags=["Batches & Expiry"])
anyone = Depends(require_roles(*ALL_ROLES))
ops = Depends(require_roles(*ALL_ROLES))


@router.get("", dependencies=[anyone])
def list_batches(medicine_id: int | None = None, supplier_id: int | None = None, expiry_class: str | None = None, search: str = "",
                 in_stock_only: bool = False, db: Session = Depends(get_db)):
    th, rec = expiry_thresholds(db), active_recall_keys(db)
    q = select(Batch).join(Medicine).order_by(Batch.expiry_date)
    if medicine_id: q = q.where(Batch.medicine_id == medicine_id)
    if supplier_id: q = q.where(Batch.supplier_id == supplier_id)
    if in_stock_only: q = q.where(Batch.available_qty > 0)
    if search: q = q.where(Medicine.name.ilike(f"%{search}%") | Batch.batch_number.ilike(f"%{search}%"))
    rows = [batch_dict(b, th, recalled_keys=rec) for b in db.scalars(q)]
    if expiry_class:
        rows = [r for r in rows if r["expiry_class"] == expiry_class or (expiry_class == "recalled" and r["status"] == "recalled")]
    return rows


@router.post("", status_code=201)
def add_batch(data: BatchIn, request: Request, user: User = ops, db: Session = Depends(get_db)):
    """Manual batch entry (opening stock / barcode intake). Purchases normally enter stock via PO receipt."""
    t = today()
    if not db.get(Medicine, data.medicine_id):
        raise HTTPException(404, "Medicine not found")
    if data.supplier_id and not db.get(Supplier, data.supplier_id):
        raise HTTPException(404, "Supplier not found")
    if data.expiry_date <= t:
        raise HTTPException(422, "Cannot add a batch that is already expired")
    if db.scalar(select(Batch).where(Batch.medicine_id == data.medicine_id, Batch.batch_number == data.batch_number, Batch.branch_id == data.branch_id)):
        raise HTTPException(409, "This batch number already exists for the medicine – use stock adjustment instead")
    with stock_lock:
        b = Batch(medicine_id=data.medicine_id, supplier_id=data.supplier_id, branch_id=data.branch_id, batch_number=data.batch_number.strip(),
                  mfg_date=data.mfg_date, expiry_date=data.expiry_date, purchase_price=data.purchase_price, selling_price=data.selling_price,
                  initial_qty=data.quantity, available_qty=data.quantity, received_date=data.received_date or t)
        db.add(b); db.flush()
        check_recalled_on_receipt(db, b.medicine_id, b)
        add_movement(db, medicine_id=b.medicine_id, batch_id=b.id, branch_id=b.branch_id, mtype="purchase", qty=b.initial_qty,
                     reason="Manual batch entry", ref_type="batch", ref_id=b.id, user_id=user.id)
        sync_branch_inventory(db, b.medicine_id, b.branch_id)
        audit.log(db, user, "batch.create", "batch", b.id, {"batch": b.batch_number, "qty": b.initial_qty}, request.client.host if request.client else "")
        db.commit()
    return batch_dict(b, expiry_thresholds(db), recalled_keys=active_recall_keys(db))


@router.get("/{bid}", dependencies=[anyone])
def batch_detail(bid: int, db: Session = Depends(get_db)):
    b = db.get(Batch, bid)
    if not b:
        raise HTTPException(404, "Batch not found")
    mv = db.scalars(select(StockMovement).where(StockMovement.batch_id == bid).order_by(StockMovement.id.desc()))
    return {**batch_dict(b, expiry_thresholds(db), recalled_keys=active_recall_keys(db)),
            "history": [{"id": m.id, "type": m.movement_type, "quantity": m.quantity, "reason": m.reason, "at": m.created_at.isoformat(), "user_id": m.user_id} for m in mv]}


@router.put("/{bid}")
def update_batch(bid: int, data: BatchUpdate, user: User = Depends(require_roles(ADMIN, "pharmacist")), db: Session = Depends(get_db)):
    b = db.get(Batch, bid)
    if not b:
        raise HTTPException(404, "Batch not found")
    changes = data.model_dump(exclude_unset=True)
    if "expiry_date" in changes and changes["expiry_date"] is None:
        raise HTTPException(422, "Expiry date is required")
    for k, v in changes.items():
        setattr(b, k, v)
    if b.mfg_date and b.mfg_date >= b.expiry_date:
        db.rollback()
        raise HTTPException(422, "Manufacturing date must be before expiry date")
    audit.log(db, user, "batch.update", "batch", b.id, {k: str(v) for k, v in changes.items()})
    db.commit()
    return batch_dict(b, expiry_thresholds(db), recalled_keys=active_recall_keys(db))


@router.post("/{bid}/adjust")
def adjust(bid: int, data: AdjustIn, request: Request, user: User = ops, db: Session = Depends(get_db)):
    b = sales_svc.adjust_stock(db, user, bid, data.delta, data.reason, ip=request.client.host if request.client else "")
    return batch_dict(b, expiry_thresholds(db), recalled_keys=active_recall_keys(db))


@router.post("/{bid}/write-off")
def write_off(bid: int, data: ReasonIn, request: Request, user: User = Depends(require_roles(ADMIN, "pharmacist")), db: Session = Depends(get_db)):
    return sales_svc.write_off_expired(db, user, bid, data.reason, ip=request.client.host if request.client else "")


@router.get("/{bid}/label", dependencies=[anyone])
def label(bid: int, db: Session = Depends(get_db)):
    """QR label payload: PT|<medicine id>|<batch no>|<expiry>."""
    import qrcode
    b = db.get(Batch, bid)
    if not b:
        raise HTTPException(404, "Batch not found")
    img = qrcode.make(f"PT|{b.medicine_id}|{b.batch_number}|{b.expiry_date.isoformat()}")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(buf.getvalue(), media_type="image/png")
