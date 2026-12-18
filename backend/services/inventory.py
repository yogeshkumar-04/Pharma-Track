"""Core stock logic: expiry classification, FEFO allocation, atomic stock changes."""
import datetime as dt
import threading
from collections import defaultdict

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.database import is_sqlite
from backend.models import Batch, BranchInventory, RecalledBatch, StockMovement
from backend.utils.common import today as _today

# SQLite has no row locks: serialise stock mutations inside this process. The conditional
# UPDATE in deduct_batch() is the real guard (and is what protects PostgreSQL deployments).
stock_lock = threading.RLock()


def classify_expiry(expiry: dt.date, today: dt.date, th: dict) -> str:
    days = (expiry - today).days
    if days < 0:
        return "expired"
    if days <= th["critical_days"]:
        return "critical"
    if days <= th["warning_days"]:
        return "warning"
    if days <= th["upcoming_days"]:
        return "upcoming"
    return "safe"


def is_sellable(b: Batch, today: dt.date | None = None) -> bool:
    return b.status == "active" and b.available_qty > 0 and b.expiry_date >= (today or _today())


def active_recall_keys(db: Session) -> set:
    return {(r.medicine_id, r.batch_number) for r in db.scalars(select(RecalledBatch).where(RecalledBatch.status == "active"))}


def sellable_batches(db: Session, medicine_id: int, branch_id: int = 1, today: dt.date | None = None, lock=False):
    today = today or _today()
    q = (select(Batch).where(Batch.medicine_id == medicine_id, Batch.branch_id == branch_id, Batch.status == "active",
                             Batch.available_qty > 0, Batch.expiry_date >= today)
         .order_by(Batch.expiry_date, Batch.id))
    if lock and not is_sqlite:
        q = q.with_for_update()
    recalled = active_recall_keys(db)
    return [b for b in db.scalars(q) if (b.medicine_id, b.batch_number) not in recalled]


def fefo_allocate(db: Session, medicine_id: int, branch_id: int, qty: int, today: dt.date | None = None):
    """First-Expiry-First-Out plan: [(batch, units)]. Expired/recalled batches are never eligible."""
    batches = sellable_batches(db, medicine_id, branch_id, today, lock=True)
    available = sum(b.available_qty for b in batches)
    if available < qty:
        raise HTTPException(409, f"Insufficient sellable stock (requested {qty}, eligible {available}). "
                                 "Expired and recalled batches are excluded.")
    plan, remaining = [], qty
    for b in batches:
        take = min(b.available_qty, remaining)
        plan.append((b, take))
        remaining -= take
        if remaining == 0:
            break
    return plan


def deduct_batch(db: Session, batch: Batch, qty: int, today: dt.date | None = None):
    """Atomic conditional decrement – can never drive stock negative, even with concurrent writers."""
    res = db.execute(update(Batch).where(Batch.id == batch.id, Batch.available_qty >= qty, Batch.status == "active",
                                         Batch.expiry_date >= (today or _today()))
                     .values(available_qty=Batch.available_qty - qty).execution_options(synchronize_session=False))
    if res.rowcount != 1:
        raise HTTPException(409, "Stock changed while processing – please retry")
    db.refresh(batch)


def add_movement(db: Session, *, medicine_id, batch_id, branch_id=1, mtype, qty, reason="", ref_type=None, ref_id=None, user_id=None, when=None):
    m = StockMovement(medicine_id=medicine_id, batch_id=batch_id, branch_id=branch_id, movement_type=mtype, quantity=qty,
                      reason=reason, reference_type=ref_type, reference_id=ref_id, user_id=user_id)
    if when:
        m.created_at = when
    db.add(m)
    return m


def sync_branch_inventory(db: Session, medicine_id: int, branch_id: int = 1):
    db.flush()
    total = sum(db.scalars(select(Batch.available_qty).where(Batch.medicine_id == medicine_id, Batch.branch_id == branch_id)))
    row = db.scalar(select(BranchInventory).where(BranchInventory.medicine_id == medicine_id, BranchInventory.branch_id == branch_id))
    if row:
        row.quantity = total
    else:
        db.add(BranchInventory(medicine_id=medicine_id, branch_id=branch_id, quantity=total))


def stock_summary(db: Session, branch_id: int | None = None, today: dt.date | None = None) -> dict:
    """{medicine_id: {physical, sellable, expired, recalled, nearest_expiry}}"""
    today = today or _today()
    q = select(Batch.medicine_id, Batch.batch_number, Batch.available_qty, Batch.status, Batch.expiry_date).where(Batch.available_qty > 0)
    if branch_id:
        q = q.where(Batch.branch_id == branch_id)
    recalled = active_recall_keys(db)
    out = defaultdict(lambda: {"physical": 0, "sellable": 0, "expired": 0, "recalled": 0, "nearest_expiry": None})
    for mid, bn, qty, status, exp in db.execute(q):
        s = out[mid]
        s["physical"] += qty
        if status == "recalled" or (mid, bn) in recalled:
            s["recalled"] += qty
        elif exp < today:
            s["expired"] += qty
        else:
            s["sellable"] += qty
            if s["nearest_expiry"] is None or exp < s["nearest_expiry"]:
                s["nearest_expiry"] = exp
    return out


def check_recalled_on_receipt(db: Session, medicine_id: int, batch: Batch):
    """A newly received batch whose number matches an active recall is blocked immediately."""
    if (medicine_id, batch.batch_number) in active_recall_keys(db):
        batch.status = "recalled"
