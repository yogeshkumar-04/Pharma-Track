"""Purchase orders and goods receipt. Stock changes ONLY when goods are received."""
import datetime as dt
import secrets

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import Batch, Medicine, Purchase, PurchaseItem, PurchaseOrder, PurchaseOrderItem, Supplier
from backend.services import audit
from backend.services.inventory import (add_movement, check_recalled_on_receipt, stock_lock, sync_branch_inventory)
from backend.utils.common import r2, today as _today

OPEN_STATUSES = ("pending_approval", "ordered", "partially_received")


def create_po(db: Session, user, data, source="manual", status="draft", today=None, ip="") -> PurchaseOrder:
    today = today or _today()
    sup = db.get(Supplier, data.supplier_id)
    if not sup or not sup.is_active:
        raise HTTPException(404, "Supplier not found or inactive")
    po = PurchaseOrder(po_number=f"PO-{today:%Y%m%d}-{secrets.token_hex(2).upper()}", supplier_id=sup.id, branch_id=data.branch_id,
                       status=status, order_date=today, expected_date=data.expected_date, notes=data.notes,
                       created_by=user.id, source=source)
    seen = set()
    for it in data.items:
        if not db.get(Medicine, it.medicine_id):
            raise HTTPException(404, f"Medicine {it.medicine_id} not found")
        if it.medicine_id in seen:
            raise HTTPException(422, "Duplicate medicine in purchase order – combine the quantities")
        seen.add(it.medicine_id)
        po.items.append(PurchaseOrderItem(medicine_id=it.medicine_id, quantity=it.quantity, unit_price=it.unit_price))
    po.total_cost = r2(sum(i.quantity * i.unit_price for i in po.items))
    db.add(po)
    db.flush()
    audit.log(db, user, "po.create", "purchase_order", po.id, {"po": po.po_number, "total": po.total_cost, "source": source}, ip)
    return po


def transition(db: Session, user, po: PurchaseOrder, new: str, ip=""):
    allowed = {"draft": {"pending_approval", "cancelled"}, "pending_approval": {"ordered", "cancelled", "draft"},
               "ordered": {"cancelled"}, "partially_received": set(), "received": set(), "cancelled": set()}
    if new not in allowed.get(po.status, set()):
        raise HTTPException(409, f"Cannot move a purchase order from '{po.status}' to '{new}'")
    if new == "cancelled" and any(i.received_qty for i in po.items):
        raise HTTPException(409, "Orders with received goods cannot be cancelled")
    old = po.status
    po.status = new
    if new == "ordered":
        po.approved_by, po.approved_at = user.id, dt.datetime.now()
    audit.log(db, user, f"po.{new}", "purchase_order", po.id, {"from": old}, ip)


def receive(db: Session, user, po: PurchaseOrder, data, today=None, ip="") -> Purchase:
    today = today or _today()
    if po.status not in ("ordered", "partially_received"):
        raise HTTPException(409, "Only approved (ordered) purchase orders can be received")
    received_date = data.received_date or today
    if received_date > today:
        raise HTTPException(422, "Received date cannot be in the future")
    with stock_lock:
        pur = Purchase(po_id=po.id, supplier_id=po.supplier_id, branch_id=po.branch_id, invoice_number=data.invoice_number,
                       received_date=received_date, expected_date=po.expected_date, documentation_complete=data.documentation_complete,
                       received_by=user.id, notes=data.notes)
        db.add(pur)
        db.flush()
        total = 0.0
        by_id = {i.id: i for i in po.items}
        for it in data.items:
            poi = by_id.get(it.po_item_id)
            if not poi:
                raise HTTPException(404, f"PO item {it.po_item_id} does not belong to this order")
            if it.quantity + it.rejected_quantity == 0:
                continue
            if poi.received_qty + it.quantity > poi.quantity:
                raise HTTPException(422, f"Receiving {it.quantity} would exceed the ordered quantity for item {poi.medicine.name}")
            if it.quantity > 0:
                if it.expiry_date <= today:
                    raise HTTPException(422, f"Cannot receive stock that is already expired ({poi.medicine.name}, batch {it.batch_number})")
                if it.mfg_date and it.mfg_date >= it.expiry_date:
                    raise HTTPException(422, "Manufacturing date must be before expiry date")
            price = it.unit_price if it.unit_price is not None else poi.unit_price
            batch = None
            if it.quantity > 0:
                batch = db.scalar(select(Batch).where(Batch.medicine_id == poi.medicine_id, Batch.batch_number == it.batch_number,
                                                      Batch.branch_id == po.branch_id))
                if batch:
                    if batch.expiry_date != it.expiry_date:
                        raise HTTPException(422, f"Batch {it.batch_number} already exists with a different expiry date")
                    batch.initial_qty += it.quantity
                    batch.available_qty += it.quantity
                else:
                    batch = Batch(medicine_id=poi.medicine_id, supplier_id=po.supplier_id, branch_id=po.branch_id, batch_number=it.batch_number,
                                  mfg_date=it.mfg_date, expiry_date=it.expiry_date, purchase_price=price, selling_price=it.selling_price,
                                  initial_qty=it.quantity, available_qty=it.quantity, received_date=received_date)
                    db.add(batch)
                    db.flush()
                    check_recalled_on_receipt(db, poi.medicine_id, batch)
                add_movement(db, medicine_id=poi.medicine_id, batch_id=batch.id, branch_id=po.branch_id, mtype="purchase",
                             qty=it.quantity, reason=f"Receipt {data.invoice_number or po.po_number}", ref_type="purchase", ref_id=pur.id, user_id=user.id)
                sync_branch_inventory(db, poi.medicine_id, po.branch_id)
            poi.received_qty += it.quantity
            pur.items.append(PurchaseItem(po_item_id=poi.id, medicine_id=poi.medicine_id, batch_id=batch.id if batch else None,
                                          batch_number=it.batch_number, quantity=it.quantity, rejected_qty=it.rejected_quantity,
                                          unit_price=price, mfg_date=it.mfg_date, expiry_date=it.expiry_date))
            total += it.quantity * price
        if not pur.items:
            raise HTTPException(422, "Nothing to receive")
        pur.total_cost = r2(total)
        po.status = "received" if all(i.received_qty >= i.quantity for i in po.items) else "partially_received"
        audit.log(db, user, "po.receive", "purchase_order", po.id, {"purchase_id": pur.id, "total": pur.total_cost, "status": po.status}, ip)
        db.commit()
    return pur
