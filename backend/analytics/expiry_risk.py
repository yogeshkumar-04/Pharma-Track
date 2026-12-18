"""Expiry risk & loss module. Three clearly separated numbers:
  * exposure  – purchase cost of stock still on hand that is approaching/past expiry (NOT a loss yet)
  * estimated – units projected to remain unsold at expiry given recent demand (an estimate)
  * realized  – write-offs actually recorded (stock movements of type expiry_writeoff)
This module never recommends selling stock merely to avoid expiry."""
import datetime as dt

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.analytics.restock import demand_stats
from backend.models import Batch, Medicine, StockMovement, Supplier
from backend.services.inventory import active_recall_keys, classify_expiry
from backend.services.settings import get_setting
from backend.utils.common import day_range, r2, today as _today


def expiry_risk(db: Session, branch_id=None, today: dt.date | None = None) -> dict:
    today = today or _today()
    th = get_setting(db, "rules")["expiry_rules"]
    risk_classes = set(get_setting(db, "expiry_risk")["risk_classes"])
    cfg = get_setting(db, "restock")
    dstats = demand_stats(db, today, cfg["lookback_days"], cfg["min_history_days"], branch_id)
    recalled = active_recall_keys(db)
    q = select(Batch, Medicine, Supplier).join(Medicine, Medicine.id == Batch.medicine_id).outerjoin(Supplier, Supplier.id == Batch.supplier_id).where(Batch.available_qty > 0)
    if branch_id:
        q = q.where(Batch.branch_id == branch_id)
    rows, by_class = [], {c: {"batches": 0, "units": 0, "exposure": 0.0} for c in ("expired", "critical", "warning", "upcoming", "safe")}
    for b, m, s in db.execute(q):
        cls = classify_expiry(b.expiry_date, today, th)
        is_recalled = b.status == "recalled" or (b.medicine_id, b.batch_number) in recalled
        value = b.available_qty * b.purchase_price
        d = by_class[cls]
        d["batches"] += 1; d["units"] += b.available_qty; d["exposure"] += value
        days = (b.expiry_date - today).days
        est_units = None
        ds = dstats.get(b.medicine_id)
        if cls in ("critical", "warning", "upcoming") and ds and ds["quality"] != "none":
            # other batches expiring earlier consume demand first (FEFO) – approximate with this batch alone
            est_units = max(0, int(round(b.available_qty - ds["avg"] * days)))
        if cls in risk_classes or cls == "expired" or is_recalled:
            rows.append({"batch_id": b.id, "medicine_id": m.id, "medicine": m.name, "strength": m.strength, "batch_number": b.batch_number,
                         "supplier": s.name if s else None, "expiry_date": b.expiry_date.isoformat(), "days_to_expiry": days,
                         "class": "recalled" if is_recalled else cls, "quantity": b.available_qty, "purchase_price": b.purchase_price,
                         "exposure_value": r2(value), "estimated_unsold_units": est_units,
                         "estimated_loss": r2(est_units * b.purchase_price) if est_units is not None else None})
    rows.sort(key=lambda r: r["days_to_expiry"])
    at_risk = [r for r in rows if r["class"] in risk_classes]
    expired_stock = [r for r in rows if r["class"] in ("expired", "recalled")]
    # realized losses from recorded write-offs
    wo = db.execute(select(StockMovement, Batch.purchase_price).join(Batch, Batch.id == StockMovement.batch_id)
                    .where(StockMovement.movement_type == "expiry_writeoff")).all()
    realized = pd.DataFrame([{"month": sm.created_at.strftime("%Y-%m"), "units": -sm.quantity, "value": -sm.quantity * pp} for sm, pp in wo])
    monthly = realized.groupby("month").sum().reset_index().to_dict("records") if not realized.empty else []
    est_rows = [r for r in rows if r["estimated_loss"] is not None]
    return {
        "as_of": today.isoformat(), "thresholds": th, "risk_classes": sorted(risk_classes),
        "by_class": {k: {**v, "exposure": r2(v["exposure"])} for k, v in by_class.items()},
        "exposure": {"at_risk_units": sum(r["quantity"] for r in at_risk), "at_risk_value": r2(sum(r["exposure_value"] for r in at_risk)),
                     "expired_or_recalled_units_on_hand": sum(r["quantity"] for r in expired_stock),
                     "expired_or_recalled_value_on_hand": r2(sum(r["exposure_value"] for r in expired_stock))},
        "estimated_future_loss": {"value": r2(sum(r["estimated_loss"] for r in est_rows)), "units": sum(r["estimated_unsold_units"] for r in est_rows),
                                  "basis": "Units projected to remain unsold by expiry at the recent average daily demand (estimate, not a loss)."},
        "realized_loss": {"units": int(realized["units"].sum()) if not realized.empty else 0, "value": r2(realized["value"].sum()) if not realized.empty else 0.0,
                          "monthly": monthly, "basis": "Recorded expiry/recall write-offs at purchase cost."},
        "batches": rows,
        "disclaimer": "Estimates are decision support only. Dispensing must follow pharmacy regulations and professional judgment; "
                      "expired or recalled stock must never be sold.",
    }
