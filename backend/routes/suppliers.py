from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.analytics.scoring import supplier_scores
from backend.auth import ADMIN, ALL_ROLES, CLINICAL, PHARMACIST, STAFF, require_roles
from backend.database import get_db
from backend.models import Medicine, Purchase, PurchaseItem, PurchaseOrder, Supplier, SupplierMedicine, User
from backend.schemas import SupplierIn, SupplierMedicineIn
from backend.services import audit
from backend.services.settings import get_setting
from backend.utils.common import r2, today
from backend.utils.serializers import supplier_dict

router = APIRouter(prefix="/api/suppliers", tags=["Suppliers"])
anyone = Depends(require_roles(*ALL_ROLES))
writers = Depends(require_roles(ADMIN, PHARMACIST, STAFF))


@router.get("", dependencies=[anyone])
def list_suppliers(include_inactive: bool = False, db: Session = Depends(get_db)):
    q = select(Supplier).order_by(Supplier.name)
    if not include_inactive:
        q = q.where(Supplier.is_active == True)  # noqa: E712
    sc = supplier_scores(db)
    return [{**supplier_dict(s), "score": sc[s.id]["score"], "confidence": sc[s.id]["confidence"]} for s in db.scalars(q)]


@router.post("", status_code=201)
def create_supplier(data: SupplierIn, user: User = writers, db: Session = Depends(get_db)):
    if db.scalar(select(Supplier).where(func.lower(Supplier.name) == data.name.lower())):
        raise HTTPException(409, "Supplier already exists")
    s = Supplier(**data.model_dump())
    db.add(s); db.flush()
    audit.log(db, user, "supplier.create", "supplier", s.id, {"name": s.name})
    db.commit()
    return supplier_dict(s)


@router.get("/comparison", dependencies=[anyone])
def comparison(db: Session = Depends(get_db)):
    """Supplier comparison dashboard: scores, components and the weights used."""
    sc = supplier_scores(db)
    return {"weights": get_setting(db, "supplier_score_weights"), "suppliers": sorted(sc.values(), key=lambda x: -(x["score"] or -1))}


@router.get("/price-comparison", dependencies=[anyone])
def price_comparison(medicine_id: int, db: Session = Depends(get_db)):
    cat = [{"supplier_id": sm.supplier_id, "supplier": sup.name, "unit_price": sm.unit_price, "lead_time_days": sm.lead_time_days, "source": "catalogue"}
           for sm, sup in db.execute(select(SupplierMedicine, Supplier).join(Supplier).where(SupplierMedicine.medicine_id == medicine_id))]
    last = {}
    for pi, sid, d in db.execute(select(PurchaseItem, Purchase.supplier_id, Purchase.received_date).join(Purchase).where(PurchaseItem.medicine_id == medicine_id).order_by(Purchase.received_date)):
        last[sid] = {"last_paid": pi.unit_price, "last_date": d.isoformat()}
    for c in cat:
        c.update(last.pop(c["supplier_id"], {}))
    for sid, v in last.items():
        c = {"supplier_id": sid, "supplier": db.get(Supplier, sid).name, "unit_price": None, "source": "history", **v}
        cat.append(c)
    return sorted(cat, key=lambda c: c.get("unit_price") if c.get("unit_price") is not None else 1e12)


@router.get("/{sid}", dependencies=[anyone])
def supplier_detail(sid: int, db: Session = Depends(get_db)):
    s = db.get(Supplier, sid)
    if not s:
        raise HTTPException(404, "Supplier not found")
    sc = supplier_scores(db)[sid]
    meds = [{"id": sm.id, "medicine_id": sm.medicine_id, "medicine": m.name, "strength": m.strength, "unit_price": sm.unit_price, "lead_time_days": sm.lead_time_days}
            for sm, m in db.execute(select(SupplierMedicine, Medicine).join(Medicine).where(SupplierMedicine.supplier_id == sid))]
    pos = db.scalars(select(PurchaseOrder).where(PurchaseOrder.supplier_id == sid).order_by(PurchaseOrder.id.desc()).limit(50))
    recs = db.scalars(select(Purchase).where(Purchase.supplier_id == sid).order_by(Purchase.received_date.desc()).limit(50))
    return {**supplier_dict(s), "score": sc, "medicines": meds,
            "orders": [{"po_number": p.po_number, "status": p.status, "order_date": p.order_date.isoformat(), "expected_date": p.expected_date.isoformat() if p.expected_date else None, "total": p.total_cost,
                        "overdue": bool(p.expected_date and p.expected_date < today() and p.status in ("ordered", "partially_received"))} for p in pos],
            "receipts": [{"id": r.id, "invoice": r.invoice_number, "received_date": r.received_date.isoformat(), "expected_date": r.expected_date.isoformat() if r.expected_date else None,
                          "on_time": (r.received_date <= r.expected_date) if r.expected_date else None, "total": r.total_cost} for r in recs]}


@router.put("/{sid}")
def update_supplier(sid: int, data: SupplierIn, user: User = writers, db: Session = Depends(get_db)):
    s = db.get(Supplier, sid)
    if not s:
        raise HTTPException(404, "Supplier not found")
    if data.rating != s.rating and user.role.name == STAFF:
        raise HTTPException(403, "Only pharmacists/admins can change supplier ratings")
    for k, v in data.model_dump().items():
        setattr(s, k, v)
    audit.log(db, user, "supplier.update", "supplier", s.id)
    db.commit()
    return supplier_dict(s)


@router.post("/{sid}/medicines", status_code=201)
def set_supplier_medicine(sid: int, data: SupplierMedicineIn, user: User = writers, db: Session = Depends(get_db)):
    if not db.get(Supplier, sid) or not db.get(Medicine, data.medicine_id):
        raise HTTPException(404, "Supplier or medicine not found")
    sm = db.scalar(select(SupplierMedicine).where(SupplierMedicine.supplier_id == sid, SupplierMedicine.medicine_id == data.medicine_id))
    if sm:
        sm.unit_price, sm.lead_time_days = data.unit_price, data.lead_time_days
    else:
        db.add(SupplierMedicine(supplier_id=sid, **data.model_dump()))
    audit.log(db, user, "supplier.price_set", "supplier", sid, data.model_dump())
    db.commit()
    return {"ok": True}


@router.delete("/{sid}/medicines/{mid}")
def remove_supplier_medicine(sid: int, mid: int, user: User = writers, db: Session = Depends(get_db)):
    sm = db.scalar(select(SupplierMedicine).where(SupplierMedicine.supplier_id == sid, SupplierMedicine.medicine_id == mid))
    if sm:
        db.delete(sm)
        db.commit()
    return {"ok": True}
