"""Smart restock analyzer.
  Reorder Point        = avg daily demand x supplier lead time + safety stock
  Recommended quantity = target stock - projected available stock
  Projected available  = sellable stock now + quantity already on order (not yet received)
"""
import datetime as dt
import math

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.analytics.frames import sales_frame
from backend.analytics.scoring import supplier_scores
from backend.models import Medicine, Purchase, PurchaseOrder, PurchaseOrderItem, Supplier, SupplierMedicine, PurchaseItem
from backend.services.inventory import stock_summary
from backend.services.settings import get_setting
from backend.utils.common import r2, today as _today


def pending_quantities(db: Session, count_pending_approval=True) -> dict:
    statuses = ["ordered", "partially_received"] + (["pending_approval"] if count_pending_approval else [])
    rows = db.execute(select(PurchaseOrderItem.medicine_id, func.sum(PurchaseOrderItem.quantity - PurchaseOrderItem.received_qty))
                      .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.po_id)
                      .where(PurchaseOrder.status.in_(statuses)).group_by(PurchaseOrderItem.medicine_id)).all()
    return {m: int(q or 0) for m, q in rows}


def historical_lead_times(db: Session) -> dict:
    rows = db.execute(select(PurchaseOrder.supplier_id, Purchase.received_date, PurchaseOrder.order_date)
                      .join(PurchaseOrder, PurchaseOrder.id == Purchase.po_id)).all()
    d = {}
    for sid, rec, order in rows:
        d.setdefault(sid, []).append((rec - order).days)
    return {s: float(np.mean(v)) for s, v in d.items() if v}


def demand_stats(db: Session, today: dt.date, lookback: int, min_hist: int, branch_id=None) -> dict:
    allsales = sales_frame(db, None, today, branch_id=branch_id)
    if allsales.empty:
        return {}
    system_start = allsales["day"].min().date()
    start = max(today - dt.timedelta(days=lookback - 1), system_start)
    days = (today - start).days + 1
    win = allsales[allsales["day"] >= pd.Timestamp(start)]
    idx = pd.date_range(start, today)
    out = {}
    for mid, g in win.groupby("medicine_id"):
        s = g.groupby("day")["net_qty"].sum().reindex(idx, fill_value=0)
        out[int(mid)] = {"avg": float(s.mean()), "std": float(s.std(ddof=0)), "days": days, "total": float(s.sum()),
                         "quality": "sufficient" if days >= min_hist and s.sum() > 0 else ("limited" if s.sum() > 0 else "none")}
    return out


def compute_restock(db: Session, branch_id=None, today: dt.date | None = None, only_needed=True) -> list[dict]:
    today = today or _today()
    cfg = get_setting(db, "restock")
    stock = stock_summary(db, branch_id, today)
    pend = pending_quantities(db, cfg["count_pending_approval"])
    dstats = demand_stats(db, today, cfg["lookback_days"], cfg["min_history_days"], branch_id)
    scores = supplier_scores(db, today)
    hist_lt = historical_lead_times(db)
    cat = {}
    for sm, sup in db.execute(select(SupplierMedicine, Supplier).join(Supplier, Supplier.id == SupplierMedicine.supplier_id).where(Supplier.is_active == True)):  # noqa
        cat.setdefault(sm.medicine_id, []).append((sup, sm.unit_price, sm.lead_time_days))
    last_price = {}
    for pi, sid in db.execute(select(PurchaseItem, Purchase.supplier_id).join(Purchase, Purchase.id == PurchaseItem.purchase_id).order_by(Purchase.received_date)):
        last_price[pi.medicine_id] = (sid, pi.unit_price)
    out = []
    for med in db.scalars(select(Medicine).where(Medicine.is_archived == False)):  # noqa: E712
        st = stock.get(med.id, {"sellable": 0, "physical": 0})
        ds = dstats.get(med.id, {"avg": 0.0, "std": 0.0, "quality": "none", "days": 0})
        # supplier choice: lowest price adjusted by supplier score
        cands = []
        for sup, price, lt in cat.get(med.id, []):
            sc = (scores.get(sup.id) or {}).get("score")
            cands.append({"supplier_id": sup.id, "supplier": sup.name, "unit_price": price, "lead_time_days": lt or hist_lt.get(sup.id) or cfg["default_lead_time_days"],
                          "score": sc, "eff": price / ((sc / 100) if sc else 0.7) if price else 0})
        if not cands and med.id in last_price:
            sid, price = last_price[med.id]
            s = db.get(Supplier, sid)
            if s and s.is_active:
                cands.append({"supplier_id": sid, "supplier": s.name, "unit_price": price, "lead_time_days": hist_lt.get(sid) or cfg["default_lead_time_days"],
                              "score": (scores.get(sid) or {}).get("score"), "eff": price})
        cands.sort(key=lambda c: c["eff"])
        best = cands[0] if cands else None
        lead = best["lead_time_days"] if best else cfg["default_lead_time_days"]
        if ds["quality"] == "sufficient":
            safety = cfg["safety_z"] * ds["std"] * math.sqrt(max(lead, 1))
        else:
            safety = 3 * ds["avg"]  # limited data: 3 days of cover
        rop = ds["avg"] * lead + safety
        eff_rop = max(rop, med.reorder_level)
        target = max(ds["avg"] * (lead + cfg["cover_days"]) + safety, eff_rop + med.min_stock)
        pending = pend.get(med.id, 0)
        projected = st["sellable"] + pending
        qty = max(0, math.ceil(target - projected)) if projected <= eff_rop else 0
        price = best["unit_price"] if best else None
        reasons = []
        if qty:
            if st["sellable"] == 0:
                reasons.append("out of sellable stock")
            reasons.append(f"projected stock {projected} (on hand {st['sellable']} + on order {pending}) is at/below reorder point {eff_rop:.0f}")
            reasons.append(f"avg demand {ds['avg']:.1f}/day x lead time {lead}d" if ds["quality"] != "none" else "no recent sales – based on medicine reorder level")
            if ds["quality"] == "limited":
                reasons.append("limited sales history")
        elif pending and st["sellable"] + 0 <= eff_rop:
            reasons.append(f"{pending} units already on order cover the need")
        rec = {"medicine_id": med.id, "medicine": med.name, "strength": med.strength, "current_stock": st["sellable"],
               "pending_orders": pending, "avg_daily_demand": round(ds["avg"], 2), "lead_time_days": lead, "safety_stock": round(safety, 1),
               "reorder_point": round(eff_rop, 1), "target_stock": round(target, 1), "recommended_qty": qty, "data_quality": ds["quality"],
               "supplier_id": best["supplier_id"] if best else None, "supplier": best["supplier"] if best else None, "unit_price": price,
               "estimated_cost": r2(qty * price) if price is not None else None, "reason": "; ".join(reasons),
               "alternatives": [{"supplier": c["supplier"], "unit_price": c["unit_price"]} for c in cands[1:4]]}
        if qty or not only_needed:
            out.append(rec)
    out.sort(key=lambda r: (r["current_stock"] > 0, -(r["recommended_qty"])))
    return out
