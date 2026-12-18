import datetime as dt

from backend.services.inventory import classify_expiry
from backend.utils.common import today as _today


def medicine_dict(m, stock=None, extra=True):
    d = {"id": m.id, "code": f"MED-{m.id:05d}", "name": m.name, "generic_name": m.generic_name, "brand_name": m.brand_name,
         "category_id": m.category_id, "category": m.category.name if m.category else None, "manufacturer": m.manufacturer,
         "dosage_form": m.dosage_form, "strength": m.strength, "unit": m.unit, "barcode": m.barcode, "description": m.description,
         "min_stock": m.min_stock, "reorder_level": m.reorder_level, "is_archived": m.is_archived, "created_at": m.created_at.isoformat()}
    if stock is not None:
        s = stock.get(m.id, {"physical": 0, "sellable": 0, "expired": 0, "recalled": 0, "nearest_expiry": None})
        d.update(total_stock=s["physical"], sellable_stock=s["sellable"], expired_stock=s["expired"], recalled_stock=s["recalled"],
                 nearest_expiry=s["nearest_expiry"].isoformat() if s["nearest_expiry"] else None,
                 stock_status="out" if s["sellable"] == 0 else ("low" if s["sellable"] <= m.min_stock else "ok"))
    return d


def batch_dict(b, th, today=None, recalled_keys=()):
    today = today or _today()
    cls = classify_expiry(b.expiry_date, today, th)
    rec = b.status == "recalled" or (b.medicine_id, b.batch_number) in recalled_keys
    return {"id": b.id, "medicine_id": b.medicine_id, "medicine": b.medicine.name, "strength": b.medicine.strength, "batch_number": b.batch_number,
            "supplier_id": b.supplier_id, "supplier": b.supplier.name if b.supplier else None, "branch_id": b.branch_id,
            "mfg_date": b.mfg_date.isoformat() if b.mfg_date else None, "expiry_date": b.expiry_date.isoformat(),
            "days_to_expiry": (b.expiry_date - today).days, "expiry_class": cls, "purchase_price": b.purchase_price,
            "selling_price": b.selling_price, "initial_qty": b.initial_qty, "available_qty": b.available_qty,
            "received_date": b.received_date.isoformat(), "status": "recalled" if rec else b.status,
            "sellable": (not rec) and cls != "expired" and b.available_qty > 0}


def supplier_dict(s):
    return {"id": s.id, "name": s.name, "contact_person": s.contact_person, "phone": s.phone, "email": s.email, "address": s.address,
            "gstin": s.gstin, "categories": s.categories, "payment_terms": s.payment_terms, "rating": s.rating, "is_active": s.is_active}


def po_dict(po, full=True):
    d = {"id": po.id, "po_number": po.po_number, "supplier_id": po.supplier_id, "supplier": po.supplier.name, "status": po.status,
         "order_date": po.order_date.isoformat(), "expected_date": po.expected_date.isoformat() if po.expected_date else None,
         "total_cost": po.total_cost, "notes": po.notes, "source": po.source, "branch_id": po.branch_id,
         "overdue": bool(po.expected_date and po.expected_date < _today() and po.status in ("ordered", "partially_received"))}
    if full:
        d["items"] = [{"id": i.id, "medicine_id": i.medicine_id, "medicine": i.medicine.name, "strength": i.medicine.strength,
                       "quantity": i.quantity, "received_qty": i.received_qty, "unit_price": i.unit_price} for i in po.items]
    return d


def alert_dict(a):
    return {"id": a.id, "type": a.alert_type, "severity": a.severity, "title": a.title, "message": a.message, "status": a.status,
            "medicine_id": a.medicine_id, "batch_id": a.batch_id, "supplier_id": a.supplier_id, "created_at": a.created_at.isoformat(),
            "read_at": a.read_at.isoformat() if a.read_at else None, "resolved_at": a.resolved_at.isoformat() if a.resolved_at else None,
            "resolution_note": a.resolution_note}


def user_dict(u):
    return {"id": u.id, "username": u.username, "full_name": u.full_name, "email": u.email, "role": u.role.name, "branch_id": u.branch_id,
            "is_active": u.is_active, "last_login": u.last_login.isoformat() if u.last_login else None}
