import datetime as dt

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.analytics import forecast as fc, scoring
from backend.analytics.expiry_risk import expiry_risk
from backend.analytics.frames import sales_frame
from backend.analytics.restock import compute_restock
from backend.analytics.sales_profit import purchase_expenses, sales_profit
from backend.auth import ADMIN, ALL_ROLES, CLINICAL, PHARMACIST, current_user, require_roles
from backend.database import get_db
from backend.models import Alert, AuditLog, Batch, Medicine, MedicineCategory, PurchaseOrder, Supplier, User
from backend.schemas import RestockApproveIn
from backend.services import audit, purchasing
from backend.schemas import POIn, POItemIn
from backend.services.inventory import stock_summary
from backend.utils.common import r2, today

router = APIRouter(prefix="/api", tags=["Analytics"])
anyone = Depends(require_roles(*ALL_ROLES))
pharm = Depends(require_roles(ADMIN, PHARMACIST))


@router.get("/dashboard")
def dashboard(branch_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    t = today()
    month_start = t.replace(day=1)
    stock = stock_summary(db, branch_id, t)
    meds = db.scalars(select(Medicine).where(Medicine.is_archived == False)).all()  # noqa: E712
    cats = {c.id: c.name for c in db.scalars(select(MedicineCategory))}
    low = out = 0
    for m in meds:
        s = stock.get(m.id, {"sellable": 0})["sellable"]
        if s == 0: out += 1
        elif s <= m.min_stock: low += 1
    er = expiry_risk(db, branch_id, t)
    batches = db.scalars(select(Batch).where(Batch.available_qty > 0, *( [Batch.branch_id == branch_id] if branch_id else []))).all()
    inv_value = sum(b.available_qty * b.purchase_price for b in batches)
    sf = sales_frame(db, t - dt.timedelta(days=364), t, branch_id=branch_id)
    month_rev = float(sf[sf["day"] >= pd.Timestamp(month_start)]["revenue"].sum()) if not sf.empty else 0.0
    daily = (sf[sf["day"] >= pd.Timestamp(t - dt.timedelta(days=29))].groupby("day")["revenue"].sum().reindex(pd.date_range(t - dt.timedelta(days=29), t), fill_value=0.0)
             if not sf.empty else pd.Series(dtype=float))
    monthly = sf.groupby(sf["day"].dt.strftime("%Y-%m"))["revenue"].sum() if not sf.empty else pd.Series(dtype=float)
    top = (sf[sf["day"] >= pd.Timestamp(t - dt.timedelta(days=29))].groupby("medicine")["net_qty"].sum().sort_values(ascending=False).head(8) if not sf.empty else pd.Series(dtype=float))
    cat_val = {}
    for b in batches:
        n = cats.get(b.medicine.category_id, "Uncategorised")
        cat_val[n] = cat_val.get(n, 0) + b.available_qty
    sc = scoring.supplier_scores(db)
    pending_pos = db.scalar(select(func.count()).select_from(PurchaseOrder).where(PurchaseOrder.status.in_(["pending_approval", "ordered", "partially_received"])))
    activity = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(10))
    crit = db.scalars(select(Alert).where(Alert.severity == "critical", Alert.status.in_(["active", "read"])).order_by(Alert.id.desc()).limit(8))
    by_class = er["by_class"]
    resp = {
        "kpis": {"total_medicines": len(meds), "total_stock_units": sum(s["physical"] for s in stock.values()), "inventory_value": r2(inv_value),
                 "expiring_soon_batches": by_class["critical"]["batches"] + by_class["warning"]["batches"] + by_class["upcoming"]["batches"],
                 "expired_batches": by_class["expired"]["batches"], "low_stock": low, "out_of_stock": out, "monthly_revenue": r2(month_rev),
                 "monthly_purchases": r2(purchase_expenses(db, month_start, t, branch_id=branch_id)),
                 "expiry_exposure": er["exposure"]["at_risk_value"], "expired_stock_value": er["exposure"]["expired_or_recalled_value_on_hand"],
                 "realized_expiry_loss": er["realized_loss"]["value"], "pending_purchase_orders": pending_pos},
        "charts": {"daily_sales": {"labels": [d.date().isoformat() for d in daily.index], "values": [round(float(v), 2) for v in daily.values]},
                   "monthly_revenue": {"labels": list(monthly.index)[-12:], "values": [round(float(v), 2) for v in monthly.values][-12:]},
                   "category_distribution": {"labels": list(cat_val), "values": list(cat_val.values())},
                   "expiry_risk": {"labels": ["Expired", "Critical", "Warning", "Upcoming", "Safe"], "values": [by_class[k]["batches"] for k in ("expired", "critical", "warning", "upcoming", "safe")]},
                   "stock_availability": {"labels": ["In stock", "Low stock", "Out of stock"], "values": [len(meds) - low - out, low, out]},
                   "supplier_performance": {"labels": [v["supplier"] for v in sc.values() if v["score"] is not None], "values": [v["score"] for v in sc.values() if v["score"] is not None]},
                   "top_selling": {"labels": list(top.index), "values": [int(v) for v in top.values]}},
        "recent_activity": [{"user": a.user.username if a.user else "system", "action": a.action, "entity": a.entity, "at": a.created_at.isoformat()} for a in activity],
        "critical_alerts": [{"id": a.id, "title": a.title, "type": a.alert_type, "at": a.created_at.isoformat()} for a in crit],
    }
    if user.role.name == "inventory_staff":  # revenue / profit figures are not shown to inventory staff
        for k in ("monthly_revenue", "monthly_purchases", "realized_expiry_loss"):
            resp["kpis"][k] = None
        resp["charts"]["daily_sales"] = {"labels": [], "values": []}
        resp["charts"]["monthly_revenue"] = {"labels": [], "values": []}
    return resp


def _flt(branch_id, medicine_id, category_id, supplier_id):
    return {k: v for k, v in dict(branch_id=branch_id, medicine_id=medicine_id, category_id=category_id, supplier_id=supplier_id).items() if v}


@router.get("/analytics/sales-profit", dependencies=[pharm])
def sales_profit_api(start: dt.date | None = None, end: dt.date | None = None, branch_id: int | None = None, medicine_id: int | None = None,
                     category_id: int | None = None, supplier_id: int | None = None, db: Session = Depends(get_db)):
    if start and end and start > end:
        raise HTTPException(422, "Start date must not be after end date")
    return sales_profit(db, start, end, **_flt(branch_id, medicine_id, category_id, supplier_id))


@router.get("/analytics/expiry-risk", dependencies=[anyone])
def expiry_risk_api(branch_id: int | None = None, db: Session = Depends(get_db)):
    return expiry_risk(db, branch_id)


@router.get("/analytics/forecast", dependencies=[pharm])
def forecast_overview(horizon: int = 30, db: Session = Depends(get_db)):
    return fc.forecast_overview(db, max(7, min(horizon, 90)))


@router.get("/analytics/forecast/{mid}", dependencies=[pharm])
def forecast_one(mid: int, horizon: int = 30, db: Session = Depends(get_db)):
    if not db.get(Medicine, mid):
        raise HTTPException(404, "Medicine not found")
    return fc.forecast_medicine(db, mid, max(7, min(horizon, 90)))


@router.get("/analytics/ptis", dependencies=[pharm])
def ptis_api(db: Session = Depends(get_db)):
    res = scoring.save_snapshot(db)
    db.commit()
    return {**res, "history": scoring.history(db)}


@router.post("/analytics/ptis/backfill")
def ptis_backfill(months: int = 6, user: User = Depends(require_roles(ADMIN)), db: Session = Depends(get_db)):
    scoring.backfill_history(db, max(1, min(months, 24)))
    db.commit()
    return {"history": scoring.history(db)}


@router.get("/restock", dependencies=[anyone])
def restock(show_all: bool = False, branch_id: int | None = None, db: Session = Depends(get_db)):
    return compute_restock(db, branch_id, only_needed=not show_all)


@router.post("/restock/approve")
def restock_approve(data: RestockApproveIn, request: Request, user: User = Depends(require_roles(ADMIN, PHARMACIST)), db: Session = Depends(get_db)):
    """Turns reviewed suggestions into approved purchase orders (one per supplier). Quantities are re-validated against the current analysis."""
    current = {r["medicine_id"]: r for r in compute_restock(db, None, only_needed=False)}
    by_sup: dict[int, list] = {}
    for it in data.items:
        rec = current.get(it.medicine_id)
        if not rec:
            raise HTTPException(404, f"Medicine {it.medicine_id} not found")
        price = it.unit_price if it.unit_price is not None else (rec["unit_price"] if rec["supplier_id"] == it.supplier_id else None)
        if price is None:
            raise HTTPException(422, f"No known price for {rec['medicine']} from this supplier – provide unit_price")
        by_sup.setdefault(it.supplier_id, []).append(POItemIn(medicine_id=it.medicine_id, quantity=it.quantity, unit_price=price))
    created = []
    for sid, items in by_sup.items():
        lt = max(current[i.medicine_id]["lead_time_days"] for i in items)
        po = purchasing.create_po(db, user, POIn(supplier_id=sid, items=items, expected_date=today() + dt.timedelta(days=lt), notes="Created from Smart Restock recommendations"),
                                  source="restock", status="ordered", ip=request.client.host if request.client else "")
        po.approved_by, po.approved_at = user.id, dt.datetime.now()
        created.append({"id": po.id, "po_number": po.po_number, "supplier": po.supplier.name, "total_cost": po.total_cost})
    db.commit()
    return {"created": created}
