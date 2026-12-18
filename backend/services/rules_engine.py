"""JSON-configured rule engine producing de-duplicated alerts.
Each rule yields candidate alerts with a stable dedupe_key. An alert is only created if no
unresolved alert with the same key exists; unresolved alerts whose condition has cleared are auto-resolved."""
import datetime as dt

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.analytics.frames import sales_frame
from backend.models import Alert, Batch, Medicine, Notification, PurchaseOrder, RecalledBatch, StockMovement
from backend.services.inventory import classify_expiry, stock_summary
from backend.services.settings import get_rules
from backend.utils.common import day_range, now, today as _today

EXPIRY_TYPES = {"expired": ("expired_batch", "critical"), "critical": ("critical_expiry", "critical"),
                "warning": ("expiry", "warning"), "upcoming": ("expiry", "info")}
AUTO_TYPES = ["expiry", "critical_expiry", "expired_batch", "low_stock", "out_of_stock", "restock_reminder", "supplier_delay", "recall", "unusual_movement"]


def _cand(atype, sev, title, msg, key, **ids):
    return {"alert_type": atype, "severity": sev, "title": title, "message": msg, "dedupe_key": key, **ids}


def evaluate(db: Session, today: dt.date | None = None) -> tuple[list[dict], set]:
    """Returns (candidates, evaluated_types). Pure read – nothing is written."""
    today = today or _today()
    rules = get_rules(db)
    cands, evaluated = [], set()
    meds = {m.id: m for m in db.scalars(select(Medicine).where(Medicine.is_archived == False))}  # noqa: E712
    # 1-3 expiry
    evaluated.update(["expiry", "critical_expiry", "expired_batch"])
    th = rules["expiry_rules"]
    for b in db.scalars(select(Batch).where(Batch.available_qty > 0)):
        m = meds.get(b.medicine_id)
        if not m:
            continue
        cls = classify_expiry(b.expiry_date, today, th)
        if cls == "safe":
            continue
        atype, sev = EXPIRY_TYPES[cls]
        days = (b.expiry_date - today).days
        txt = f"expired {-days} day(s) ago" if days < 0 else f"expires in {days} day(s)"
        cands.append(_cand(atype, sev, f"{m.name} batch {b.batch_number} {txt}",
                           f"{b.available_qty} units on hand, expiry {b.expiry_date}. Expired or recalled stock must not be dispensed.",
                           f"{atype}:{b.id}", medicine_id=m.id, batch_id=b.id, supplier_id=b.supplier_id, branch_id=b.branch_id))
    # 4-5 stock levels
    stock = stock_summary(db, None, today)
    ever = {mid for (mid,) in db.execute(select(Batch.medicine_id).distinct())}
    sr = rules["stock_rules"]
    if sr["enable_low_stock_alert"]:
        evaluated.add("low_stock")
    if sr["enable_out_of_stock_alert"]:
        evaluated.add("out_of_stock")
    for m in meds.values():
        s = stock.get(m.id, {"sellable": 0})["sellable"]
        if s == 0 and sr["enable_out_of_stock_alert"] and (m.id in ever or m.min_stock > 0):
            cands.append(_cand("out_of_stock", "critical", f"{m.name} is out of stock", "No sellable units available (expired/recalled stock excluded).",
                               f"out_of_stock:{m.id}", medicine_id=m.id))
        elif 0 < s <= m.min_stock and sr["enable_low_stock_alert"]:
            cands.append(_cand("low_stock", "warning", f"{m.name} is low on stock", f"{s} sellable units, minimum level {m.min_stock}.",
                               f"low_stock:{m.id}", medicine_id=m.id))
    # 6 restock reminder
    if sr.get("enable_restock_reminder"):
        evaluated.add("restock_reminder")
        from backend.analytics.restock import compute_restock
        for r in compute_restock(db, None, today):
            if r["data_quality"] != "none" or r["current_stock"] <= r["reorder_point"]:
                cands.append(_cand("restock_reminder", "info", f"Restock {r['medicine']}: order {r['recommended_qty']} units",
                                   r["reason"], f"restock:{r['medicine_id']}", medicine_id=r["medicine_id"], supplier_id=r["supplier_id"]))
    # 7 supplier delays
    if rules["supplier_rules"]["enable_delay_alert"]:
        evaluated.add("supplier_delay")
        crit = rules["supplier_rules"]["critical_delay_days"]
        for po in db.scalars(select(PurchaseOrder).where(PurchaseOrder.status.in_(["ordered", "partially_received"]), PurchaseOrder.expected_date.is_not(None))):
            late = (today - po.expected_date).days
            if late > 0:
                cands.append(_cand("supplier_delay", "critical" if late >= crit else "warning", f"{po.po_number} is {late} day(s) late",
                                   f"Supplier {po.supplier.name} promised delivery by {po.expected_date}.", f"supplier_delay:{po.id}",
                                   supplier_id=po.supplier_id, branch_id=po.branch_id))
    # 8 recalls
    if rules["recall_rules"]["enable_recall_alert"]:
        evaluated.add("recall")
        for rc in db.scalars(select(RecalledBatch).where(RecalledBatch.status == "active")):
            for b in db.scalars(select(Batch).where(Batch.medicine_id == rc.medicine_id, Batch.batch_number == rc.batch_number, Batch.available_qty > 0)):
                cands.append(_cand("recall", "critical", f"RECALL: {rc.medicine.name} batch {rc.batch_number}",
                                   f"{b.available_qty} units quarantined (blocked from sale). Reason: {rc.reason[:150]}", f"recall:{rc.id}:{b.id}",
                                   medicine_id=rc.medicine_id, batch_id=b.id, branch_id=b.branch_id))
    # 9 unusual movement
    mr = rules["movement_rules"]
    if mr["enable_unusual_movement_alert"]:
        evaluated.add("unusual_movement")
        sf = sales_frame(db, today - dt.timedelta(days=mr["lookback_days"]), today)
        if not sf.empty:
            idx = pd.date_range(today - dt.timedelta(days=mr["lookback_days"]), today)
            for mid, g in sf.groupby("medicine_id"):
                s = g.groupby("day")["quantity"].sum().reindex(idx, fill_value=0)
                hist, last = s.iloc[:-1], s.iloc[-1]
                if len(hist) >= mr["min_history_days"] and (hist > 0).sum() >= 3 and last >= mr["min_units"]:
                    if last > hist.mean() + mr["zscore_threshold"] * max(hist.std(ddof=0), 1e-9) and mid in meds:
                        cands.append(_cand("unusual_movement", "warning", f"Unusual sales volume: {meds[mid].name}",
                                           f"{int(last)} units sold today vs. average {hist.mean():.1f}/day (threshold {mr['zscore_threshold']}σ).",
                                           f"unusual_sales:{mid}:{today}", medicine_id=mid))
        lo, hi = day_range(today, today)
        for sm in db.scalars(select(StockMovement).where(StockMovement.movement_type == "adjustment", StockMovement.created_at >= lo, StockMovement.created_at < hi)):
            if abs(sm.quantity) >= mr["adjustment_units_threshold"] and sm.medicine_id in meds:
                cands.append(_cand("unusual_movement", "warning", f"Large stock adjustment: {meds[sm.medicine_id].name}",
                                   f"{sm.quantity:+d} units adjusted ({sm.reason}).", f"unusual_adj:{sm.id}", medicine_id=sm.medicine_id, batch_id=sm.batch_id))
    return cands, evaluated


def run_rules(db: Session, today: dt.date | None = None) -> dict:
    cands, evaluated = evaluate(db, today)
    keys = {c["dedupe_key"] for c in cands}
    existing = {a.dedupe_key: a for a in db.scalars(select(Alert).where(Alert.status.in_(["active", "read"])))}
    created = resolved = 0
    for c in cands:
        if c["dedupe_key"] in existing:
            continue
        db.add(Alert(**c))
        created += 1
        if c["severity"] == "critical":
            db.add(Notification(title=c["title"], message=c["message"], severity="critical"))
    for key, a in existing.items():
        if key not in keys and a.alert_type in evaluated:
            a.status, a.resolved_at, a.resolution_note = "resolved", now(), "Auto-resolved: condition cleared"
            resolved += 1
    db.commit()
    return {"created": created, "auto_resolved": resolved, "active_conditions": len(cands)}
