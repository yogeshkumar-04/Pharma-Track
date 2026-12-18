import datetime as dt

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.analytics.expiry_risk import expiry_risk
from backend.analytics.frames import batch_qty_at, inventory_value_at, iso_index, sales_frame
from backend.models import Batch, Medicine, Purchase, PurchaseItem, StockMovement
from backend.services.inventory import stock_summary
from backend.utils.common import day_range, r2, today as _today


def _series(df, col):
    return [round(float(x), 2) for x in df[col]]


def purchase_expenses(db, start, end, branch_id=None, supplier_id=None, medicine_id=None, category_id=None) -> float:
    q = (select(PurchaseItem.quantity, PurchaseItem.unit_price).join(Purchase, Purchase.id == PurchaseItem.purchase_id)
         .where(Purchase.received_date >= start, Purchase.received_date <= end))
    if branch_id:
        q = q.where(Purchase.branch_id == branch_id)
    if supplier_id:
        q = q.where(Purchase.supplier_id == supplier_id)
    if medicine_id or category_id:
        q = q.join(Medicine, Medicine.id == PurchaseItem.medicine_id)
        if medicine_id:
            q = q.where(Medicine.id == medicine_id)
        if category_id:
            q = q.where(Medicine.category_id == category_id)
    return float(sum(qty * p for qty, p in db.execute(q)))


def sales_profit(db: Session, start: dt.date | None = None, end: dt.date | None = None, **flt) -> dict:
    end = end or _today()
    start = start or end - dt.timedelta(days=89)
    df = sales_frame(db, start, end, **flt)
    revenue, cogs = float(df["revenue"].sum()), float(df["cost"].sum())
    expenses = purchase_expenses(db, start, end, **flt)
    days = (end - start).days + 1
    daily = df.groupby("day")[["revenue", "cost", "profit"]].sum() if not df.empty else pd.DataFrame(columns=["revenue", "cost", "profit"])
    if not daily.empty:
        daily = daily.reindex(pd.date_range(start, end), fill_value=0.0)
    weekly = daily.resample("W-SUN").sum() if not daily.empty else daily
    monthly = daily.resample("MS").sum() if not daily.empty else daily
    by_med = (df.groupby(["medicine_id", "medicine"]).agg(units=("net_qty", "sum"), revenue=("revenue", "sum"), cost=("cost", "sum"), profit=("profit", "sum"))
              .reset_index().sort_values("profit", ascending=False) if not df.empty else pd.DataFrame())
    by_cat = (df.assign(category=df["category"].fillna("Uncategorised")).groupby("category").agg(units=("net_qty", "sum"), revenue=("revenue", "sum"), profit=("profit", "sum"))
              .reset_index().sort_values("revenue", ascending=False) if not df.empty else pd.DataFrame())
    med_rows = []
    for r in by_med.to_dict("records"):
        med_rows.append({"medicine_id": int(r["medicine_id"]), "medicine": r["medicine"], "units": int(r["units"]), "revenue": r2(r["revenue"]),
                         "cost": r2(r["cost"]), "profit": r2(r["profit"]), "margin_pct": round(100 * r["profit"] / r["revenue"], 1) if r["revenue"] else None})
    # slow movers: stocked medicines with the fewest units sold in the window
    stock = stock_summary(db, flt.get("branch_id"), end)
    sold = {m["medicine_id"]: m["units"] for m in med_rows}
    last_sale = df.groupby("medicine_id")["day"].max().to_dict() if not df.empty else {}
    slow = []
    for med in db.scalars(select(Medicine).where(Medicine.is_archived == False)):  # noqa: E712
        if stock.get(med.id, {}).get("sellable", 0) > 0 and (not flt.get("category_id") or med.category_id == flt["category_id"]) and (not flt.get("medicine_id") or med.id == flt["medicine_id"]):
            ls = last_sale.get(med.id)
            slow.append({"medicine_id": med.id, "medicine": med.name, "units_sold": sold.get(med.id, 0), "stock": stock[med.id]["sellable"],
                         "days_since_last_sale": (end - ls.date()).days if ls is not None else None})
    slow.sort(key=lambda r: (r["units_sold"], -r["stock"]))
    # stock turnover = COGS / average inventory value (start & end reconstructed from the movement ledger)
    inv_start = inventory_value_at(db, start - dt.timedelta(days=1), flt.get("branch_id"))
    inv_end = inventory_value_at(db, end, flt.get("branch_id"))
    avg_inv = (inv_start + inv_end) / 2
    turnover = cogs / avg_inv if avg_inv > 0 else None
    cur = batch_qty_at(db, _today(), flt.get("branch_id"))
    losses = expiry_risk(db, flt.get("branch_id"))["realized_loss"]
    return {
        "range": {"start": start.isoformat(), "end": end.isoformat(), "days": days},
        "totals": {"revenue": r2(revenue), "purchase_expenses": r2(expenses), "cogs": r2(cogs), "gross_profit": r2(revenue - cogs),
                   "margin_pct": round(100 * (revenue - cogs) / revenue, 1) if revenue else None, "units_sold": int(df["net_qty"].sum()) if not df.empty else 0,
                   "invoices": int(df["sale_id"].nunique()) if not df.empty else 0},
        "inventory": {"valuation_cost": r2((cur["qty"] * cur["purchase_price"]).sum()) if not cur.empty else 0.0,
                      "valuation_retail": r2((cur["qty"] * cur["selling_price"]).sum()) if not cur.empty else 0.0,
                      "turnover_ratio": round(turnover, 2) if turnover is not None else None,
                      "annualised_turnover": round(turnover * 365 / days, 2) if turnover is not None else None,
                      "days_inventory_outstanding": round(days / turnover, 1) if turnover else None},
        "expiry_losses_realized": losses,
        "daily": {"labels": iso_index(daily) if not daily.empty else [], "revenue": _series(daily, "revenue") if not daily.empty else [], "profit": _series(daily, "profit") if not daily.empty else []},
        "weekly": {"labels": iso_index(weekly) if not weekly.empty else [], "revenue": _series(weekly, "revenue") if not weekly.empty else []},
        "monthly": {"labels": [i.strftime("%Y-%m") for i in monthly.index] if not monthly.empty else [], "revenue": _series(monthly, "revenue") if not monthly.empty else [],
                    "profit": _series(monthly, "profit") if not monthly.empty else []},
        "by_medicine": med_rows,
        "by_category": [{"category": r["category"], "units": int(r["units"]), "revenue": r2(r["revenue"]), "profit": r2(r["profit"])} for r in by_cat.to_dict("records")],
        "best_sellers": sorted(med_rows, key=lambda r: -r["units"])[:10],
        "slow_movers": slow[:10],
    }
