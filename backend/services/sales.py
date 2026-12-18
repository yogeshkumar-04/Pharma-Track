"""Sales, returns, stock adjustments and write-offs – all stock-changing, all audited."""
import datetime as dt
import secrets

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import Batch, Medicine, Sale, SaleItem
from backend.services import audit
from backend.services.inventory import (add_movement, deduct_batch, fefo_allocate, stock_lock, sync_branch_inventory)
from backend.services.settings import get_setting
from backend.utils.common import now, r2, today as _today


def _merge(items):
    merged = {}
    for it in items:
        merged[it.medicine_id] = merged.get(it.medicine_id, 0) + it.quantity
    return merged


def preview(db: Session, items, branch_id=1, today=None):
    """FEFO allocation preview without changing anything."""
    out = []
    for mid, qty in _merge(items).items():
        med = db.get(Medicine, mid)
        if not med or med.is_archived:
            raise HTTPException(404, f"Medicine {mid} not found")
        plan = fefo_allocate(db, mid, branch_id, qty, today)
        out.append({"medicine_id": mid, "medicine": med.name, "quantity": qty, "allocations": [
            {"batch_id": b.id, "batch_number": b.batch_number, "expiry_date": b.expiry_date.isoformat(), "quantity": q,
             "unit_price": b.selling_price, "line_total": r2(q * b.selling_price)} for b, q in plan]})
    return out


def create_sale(db: Session, user, data, today=None, when=None, ip=""):
    today = today or _today()
    max_disc = get_setting(db, "sales")["max_discount_percent"]
    if data.discount_percent > max_disc:
        raise HTTPException(422, f"Discount exceeds the permitted maximum of {max_disc}%")
    with stock_lock:
        merged = _merge(data.items)
        plans = []
        for mid, qty in merged.items():
            med = db.get(Medicine, mid)
            if not med or med.is_archived:
                raise HTTPException(404, f"Medicine {mid} not found")
            plans.append((med, fefo_allocate(db, mid, data.branch_id, qty, today)))
        sale = Sale(invoice_number=f"INV-{today:%Y%m%d}-{secrets.token_hex(3).upper()}", branch_id=data.branch_id,
                    customer_name=data.customer_name, sold_by=user.id, sale_date=when or now(),
                    discount_percent=data.discount_percent, payment_method=data.payment_method, notes=data.notes)
        db.add(sale)
        db.flush()
        subtotal = 0.0
        for med, plan in plans:
            for batch, take in plan:
                deduct_batch(db, batch, take, today)
                db.add(SaleItem(sale_id=sale.id, medicine_id=med.id, batch_id=batch.id, quantity=take,
                                unit_price=batch.selling_price, unit_cost=batch.purchase_price))
                add_movement(db, medicine_id=med.id, batch_id=batch.id, branch_id=data.branch_id, mtype="sale", qty=-take,
                             ref_type="sale", ref_id=sale.id, user_id=user.id, reason=sale.invoice_number, when=when)
                subtotal += take * batch.selling_price
            sync_branch_inventory(db, med.id, data.branch_id)
        sale.subtotal = r2(subtotal)
        sale.discount_amount = r2(subtotal * data.discount_percent / 100)
        sale.total = r2(subtotal - sale.discount_amount)
        audit.log(db, user, "sale.create", "sale", sale.id, {"invoice": sale.invoice_number, "total": sale.total}, ip)
        db.commit()
    return sale


def return_sale(db: Session, user, sale_id: int, data, today=None, ip=""):
    today = today or _today()
    with stock_lock:
        sale = db.get(Sale, sale_id)
        if not sale:
            raise HTTPException(404, "Sale not found")
        refund, restocked = 0.0, 0
        for r in data.items:
            si = db.get(SaleItem, r.sale_item_id)
            if not si or si.sale_id != sale.id:
                raise HTTPException(404, f"Sale item {r.sale_item_id} not found on this sale")
            if r.quantity > si.quantity - si.returned_qty:
                raise HTTPException(422, "Return quantity exceeds the quantity sold")
            si.returned_qty += r.quantity
            refund += r.quantity * si.unit_price * (1 - sale.discount_percent / 100)
            batch = db.get(Batch, si.batch_id)
            # Returned medicines are only restocked if the batch is still safe to dispense.
            if batch.status == "active" and batch.expiry_date >= today:
                batch.available_qty += r.quantity
                restocked += r.quantity
                add_movement(db, medicine_id=si.medicine_id, batch_id=batch.id, branch_id=sale.branch_id, mtype="return",
                             qty=r.quantity, reason=data.reason, ref_type="sale", ref_id=sale.id, user_id=user.id)
            else:
                add_movement(db, medicine_id=si.medicine_id, batch_id=batch.id, branch_id=sale.branch_id, mtype="return",
                             qty=0, reason=f"{data.reason} (not restocked: batch expired/recalled)", ref_type="sale", ref_id=sale.id, user_id=user.id)
            sync_branch_inventory(db, si.medicine_id, sale.branch_id)
        sale.returned_total = r2(sale.returned_total + refund)
        audit.log(db, user, "sale.return", "sale", sale.id, {"refund": r2(refund), "restocked_units": restocked, "reason": data.reason}, ip)
        db.commit()
    return {"refund": r2(refund), "restocked_units": restocked}


def adjust_stock(db: Session, user, batch_id: int, delta: int, reason: str, mtype="adjustment", ip=""):
    with stock_lock:
        batch = db.get(Batch, batch_id)
        if not batch:
            raise HTTPException(404, "Batch not found")
        if delta < 0:
            res = db.execute(Batch.__table__.update().where(Batch.id == batch.id, Batch.available_qty >= -delta)
                             .values(available_qty=Batch.available_qty + delta))
            if res.rowcount != 1:
                raise HTTPException(422, "Adjustment would make stock negative")
        else:
            batch.available_qty += delta
        db.flush()
        db.refresh(batch)
        add_movement(db, medicine_id=batch.medicine_id, batch_id=batch.id, branch_id=batch.branch_id, mtype=mtype,
                     qty=delta, reason=reason, ref_type="batch", ref_id=batch.id, user_id=user.id)
        sync_branch_inventory(db, batch.medicine_id, batch.branch_id)
        audit.log(db, user, f"stock.{mtype}", "batch", batch.id, {"delta": delta, "reason": reason, "batch": batch.batch_number}, ip)
        db.commit()
    return batch


def write_off_expired(db: Session, user, batch_id: int, reason: str, today=None, ip=""):
    today = today or _today()
    batch = db.get(Batch, batch_id)
    if not batch:
        raise HTTPException(404, "Batch not found")
    if batch.expiry_date >= today and batch.status != "recalled":
        raise HTTPException(422, "Only expired or recalled batches can be written off")
    if batch.available_qty == 0:
        raise HTTPException(422, "Batch has no stock to write off")
    qty = batch.available_qty
    adjust_stock(db, user, batch_id, -qty, f"Write-off: {reason}", mtype="expiry_writeoff", ip=ip)
    return {"written_off": qty, "loss_value": r2(qty * batch.purchase_price)}
