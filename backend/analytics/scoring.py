"""Supplier Intelligence Score and the PharmaTrack Intelligence Score (PTIS). Fully transparent & configurable."""
import datetime as dt
import json
from collections import defaultdict

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.analytics.frames import batch_qty_at, sales_frame
from backend.models import Batch, Medicine, Purchase, PurchaseItem, PurchaseOrder, RecalledBatch, ScoreSnapshot, StockMovement, Supplier
from backend.services.inventory import classify_expiry
from backend.services.settings import get_setting
from backend.utils.common import day_range, today as _today

SUP_LABELS = {"punctuality": "Delivery punctuality", "price": "Price competitiveness", "accuracy": "Order accuracy",
              "quality": "Quality & documentation", "reliability": "Historical reliability"}


def _blend(components: dict, weights: dict):
    avail = {k: v for k, v in components.items() if v is not None and weights.get(k, 0) > 0}
    tw = sum(weights[k] for k in avail)
    if not avail or tw == 0:
        return None
    return round(sum(components[k] * weights[k] for k in avail) / tw, 1)


def supplier_scores(db: Session, as_of: dt.date | None = None) -> dict:
    as_of = as_of or _today()
    weights = get_setting(db, "supplier_score_weights")
    sups = db.scalars(select(Supplier)).all()
    pos = db.scalars(select(PurchaseOrder).where(PurchaseOrder.order_date <= as_of)).all()
    purchases = db.scalars(select(Purchase).where(Purchase.received_date <= as_of)).all()
    items = db.execute(select(PurchaseItem, Purchase.supplier_id, Purchase.received_date)
                       .join(Purchase, Purchase.id == PurchaseItem.purchase_id).where(Purchase.received_date <= as_of)).all()
    # price comparison table: avg unit price per (medicine, supplier) over the last 12 months
    rows = [(pi.medicine_id, sid, pi.unit_price, pi.quantity) for pi, sid, rd in items
            if rd >= as_of - dt.timedelta(days=365) and pi.quantity > 0]
    price = {}
    if rows:
        pdf = pd.DataFrame(rows, columns=["m", "s", "p", "q"])
        g = (pdf.assign(weighted_price=pdf["p"] * pdf["q"])
             .groupby(["m", "s"], as_index=False)
             .agg(weighted_price=("weighted_price", "sum"), quantity=("q", "sum")))
        g["avg"] = g["weighted_price"] / g["quantity"]
        for m, grp in g.groupby("m"):
            if grp.s.nunique() >= 2:
                best = grp.avg.min()
                for _, r in grp.iterrows():
                    price.setdefault(int(r.s), []).append(best / r.avg if r.avg > 0 else 1.0)
    recalled_keys = {(r.medicine_id, r.batch_number) for r in db.scalars(select(RecalledBatch))}
    out = {}
    for s in sups:
        my_pur = [p for p in purchases if p.supplier_id == s.id]
        # punctuality: receipts vs promised date, plus open orders already overdue
        timed = [p for p in my_pur if p.expected_date]
        on_time = sum(1 for p in timed if p.received_date <= p.expected_date)
        overdue = sum(1 for po in pos if po.supplier_id == s.id and po.status in ("ordered", "partially_received")
                      and po.expected_date and po.expected_date < as_of)
        n_p = len(timed) + overdue
        punctuality = 100 * on_time / n_p if n_p else None
        pr = price.get(s.id)
        price_score = 100 * float(np.mean(pr)) if pr else None
        my_items = [pi for pi, sid, rd in items if sid == s.id]
        acc_den = sum(pi.quantity + pi.rejected_qty for pi in my_items)
        accuracy = 100 * sum(pi.quantity for pi in my_items) / acc_den if acc_den else None
        quality = None
        if my_pur:
            docs = sum(1 for p in my_pur if p.documentation_complete and p.invoice_number) / len(my_pur)
            batches = {(pi.medicine_id, pi.batch_number) for pi in my_items if pi.quantity > 0}
            rec_share = (sum(1 for b in batches if b in recalled_keys) / len(batches)) if batches else 0
            quality = 100 * (0.5 * docs + 0.5 * (1 - rec_share))
        my_pos = [po for po in pos if po.supplier_id == s.id]
        done = sum(1 for po in my_pos if po.status in ("received", "partially_received"))
        cancelled = sum(1 for po in my_pos if po.status == "cancelled" and po.approved_by)
        fulfil = 100 * done / (done + cancelled) if (done + cancelled) else None
        rating = (s.rating - 1) / 4 * 100 if s.rating else None
        parts = [x for x in (fulfil, rating) if x is not None]
        reliability = float(np.mean(parts)) if parts else None
        comps = {"punctuality": punctuality, "price": price_score, "accuracy": accuracy, "quality": quality, "reliability": reliability}
        comps = {k: (round(v, 1) if v is not None else None) for k, v in comps.items()}
        out[s.id] = {"supplier_id": s.id, "supplier": s.name, "score": _blend(comps, weights), "components": comps,
                     "receipts": len(my_pur), "late_open_orders": overdue,
                     "confidence": "low" if len(my_pur) < 3 else ("medium" if len(my_pur) < 8 else "high")}
    return out


# ------------------------------------------------------------------ PTIS
def _expiry_component(db, as_of, branch_id, th, params):
    df = batch_qty_at(db, as_of, branch_id)
    if df.empty:
        return None, "No stock on hand"
    df["value"] = df["qty"] * df["purchase_price"]
    total = df["value"].sum()
    if total <= 0:
        return None, "No stock value"
    w = params["expiry_class_weights"]
    df["cls"] = [("expired" if st == "recalled" else classify_expiry(e, as_of, th)) for e, st in zip(df["expiry_date"], df["status"])]
    pen = sum(w.get(c, 0) * v for c, v in zip(df["cls"], df["value"]))
    shares = df.groupby("cls")["value"].sum() / total
    return round(100 * (1 - pen / total), 1), "Risk-weighted share of stock value by expiry class: " + ", ".join(f"{k} {v*100:.1f}%" for k, v in shares.items() if k != "safe")


def _availability_component(db, as_of, branch_id, th):
    df = batch_qty_at(db, as_of, branch_id)
    meds = db.execute(select(Medicine.id, Medicine.min_stock).where(Medicine.is_archived == False)).all()  # noqa: E712
    if not meds:
        return None, "No medicines"
    ok = df[(df["status"] == "active") & (df["expiry_date"] >= as_of)].groupby("medicine_id")["qty"].sum() if not df.empty else pd.Series(dtype=int)
    pts = []
    for mid, mn in meds:
        q = int(ok.get(mid, 0))
        pts.append(0.0 if q == 0 else (1.0 if q >= max(mn, 1) else 0.5))
    return round(100 * float(np.mean(pts)), 1), f"{sum(1 for p in pts if p == 1.0)} of {len(pts)} medicines at/above minimum, {sum(1 for p in pts if p == 0)} out of stock"


def _turnover_component(db, as_of, branch_id, params):
    start = as_of - dt.timedelta(days=89)
    df = sales_frame(db, start, as_of, branch_id=branch_id)
    if df.empty:
        return None, "No sales in the last 90 days"
    from backend.analytics.frames import inventory_value_at
    avg_inv = (inventory_value_at(db, start - dt.timedelta(days=1), branch_id) + inventory_value_at(db, as_of, branch_id)) / 2
    first = df["day"].min().date()
    days = (as_of - max(first, start)).days + 1
    if days < 14 or avg_inv <= 0:
        return None, "Less than 14 days of sales history"
    ann = (df["cost"].sum() / avg_inv) * 365 / days
    target = params["target_annual_turnover"]
    return round(min(100.0, 100 * ann / target), 1), f"Annualised turnover {ann:.1f}x vs target {target:.1f}x"


def _accuracy_component(db, as_of, branch_id, params):
    start = day_range(as_of - dt.timedelta(days=89), as_of)[0]
    end = day_range(as_of, as_of)[1]
    q = select(StockMovement.movement_type, StockMovement.quantity).where(
        StockMovement.created_at >= start, StockMovement.created_at < end)
    if branch_id is not None:
        q = q.where(StockMovement.branch_id == branch_id)
    rows = db.execute(q).all()
    adj = sum(abs(qty) for t, qty in rows if t == "adjustment")
    out = sum(abs(qty) for t, qty in rows if t in ("sale",))
    if adj + out == 0:
        return None, "No stock movements in the last 90 days"
    ratio = adj / (adj + out)
    return round(max(0.0, 100 - ratio * 100 * params["accuracy_penalty_factor"]), 1), f"Manual adjustments are {ratio*100:.1f}% of outgoing units (90 days)"


def ptis(db: Session, as_of: dt.date | None = None, branch_id=None) -> dict:
    as_of = as_of or _today()
    weights = get_setting(db, "ptis_weights")
    params = get_setting(db, "ptis_params")
    th = get_setting(db, "rules")["expiry_rules"]
    sup = supplier_scores(db, as_of)
    sup_scores = [v["score"] for v in sup.values() if v["score"] is not None and v["receipts"] > 0]
    parts = {
        "expiry": ("Expiry management", *_expiry_component(db, as_of, branch_id, th, params)),
        "availability": ("Stock availability", *_availability_component(db, as_of, branch_id, th)),
        "turnover": ("Inventory turnover", *_turnover_component(db, as_of, branch_id, params)),
        "supplier": ("Supplier reliability", (round(float(np.mean(sup_scores)), 1) if sup_scores else None),
                     f"Average Supplier Intelligence Score across {len(sup_scores)} suppliers" if sup_scores else "No supplier delivery history"),
        "accuracy": ("Inventory record accuracy", *_accuracy_component(db, as_of, branch_id, params)),
    }
    comps = [{"key": k, "label": lbl, "weight": weights[k], "score": sc, "detail": det} for k, (lbl, sc, det) in parts.items()]
    overall = _blend({c["key"]: c["score"] for c in comps}, {c["key"]: c["weight"] for c in comps})
    avail_w = sum(c["weight"] for c in comps if c["score"] is not None)
    sugg = []
    tips = {"expiry": "Review critical/expired batches on the Expiry page and plan supplier returns or compliant disposal.",
            "availability": "Act on the Smart Restock list – several medicines are below minimum or out of stock.",
            "turnover": "Stock is moving slowly relative to target; reduce order quantities for slow movers.",
            "supplier": "Compare suppliers on the Suppliers page and shift volume to better-performing suppliers.",
            "accuracy": "Frequent manual adjustments detected – run cycle counts and review adjustment reasons."}
    for c in sorted([c for c in comps if c["score"] is not None], key=lambda c: c["score"])[:3]:
        if c["score"] < 80:
            sugg.append({"parameter": c["label"], "score": c["score"], "suggestion": tips[c["key"]]})
    return {"as_of": as_of.isoformat(), "overall": overall, "components": comps, "suggestions": sugg,
            "coverage": round(avail_w / sum(weights.values()) * 100) if sum(weights.values()) else 0,
            "note": "Internal operational indicator only – not a regulatory, clinical or accreditation score. "
                    "Components without data are excluded and the remaining weights are re-normalised."}


def save_snapshot(db: Session, as_of: dt.date | None = None):
    as_of = as_of or _today()
    res = ptis(db, as_of)
    period = as_of.strftime("%Y-%m")
    row = db.scalar(select(ScoreSnapshot).where(ScoreSnapshot.period == period))
    payload = json.dumps({c["key"]: c["score"] for c in res["components"]})
    if row:
        row.as_of, row.overall, row.components = as_of, res["overall"], payload
    else:
        db.add(ScoreSnapshot(period=period, as_of=as_of, overall=res["overall"], components=payload))
    db.flush()
    return res


def backfill_history(db: Session, months: int = 6):
    """Recompute month-end scores from the ledger for the last N months."""
    t = _today()
    first = t.replace(day=1)
    for i in range(months, 0, -1):
        y, m = first.year, first.month - i
        while m <= 0:
            y, m = y - 1, m + 12
        end = (dt.date(y + (m == 12), (m % 12) + 1, 1) - dt.timedelta(days=1))
        save_snapshot(db, end)
    save_snapshot(db, t)


def history(db: Session):
    return [{"period": s.period, "as_of": s.as_of.isoformat(), "overall": s.overall, "components": json.loads(s.components)}
            for s in db.scalars(select(ScoreSnapshot).order_by(ScoreSnapshot.period))]
