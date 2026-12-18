"""AI pharmacy assistant. Every answer is built from verified database queries (read-only).
If ANTHROPIC_API_KEY is configured, Claude only rephrases the verified data; otherwise a built-in answer is returned.
It never changes stock and never gives medical advice."""
import datetime as dt
import json
import re

import httpx
import pandas as pd
from sqlalchemy.orm import Session

from backend.analytics.expiry_risk import expiry_risk
from backend.analytics.restock import compute_restock
from backend.analytics.sales_profit import sales_profit
from backend.analytics.scoring import supplier_scores
from backend.config import settings
from backend.models import Medicine
from backend.services.inventory import stock_summary
from backend.utils.common import today as _today
from sqlalchemy import select

MEDICAL = re.compile(r"diagnos|prescri|dosage|dose|treat|symptom|side effect|what should i take|can i take|interaction", re.I)
ACTION = re.compile(r"\b(delete|remove|update|change|set|add|create|place|approve|sell|adjust|write.?off|reorder now|order now|cancel)\b", re.I)


def _table(df: pd.DataFrame, limit=15):
    return {"columns": list(df.columns), "rows": df.head(limit).astype(object).where(pd.notna(df.head(limit)), None).values.tolist()} if not df.empty else None


def answer(db: Session, question: str, role: str) -> dict:
    q = question.lower()
    t = _today()
    finance_ok = role in ("admin", "pharmacist")
    if MEDICAL.search(q):
        return {"answer": "I can only answer questions about your pharmacy's inventory, suppliers and sales data. I can't provide medical advice, diagnosis, dosing or prescription guidance – please consult a qualified pharmacist or physician.", "source": "policy"}
    if ACTION.search(q) and not re.search(r"\b(which|what|how|show|list|who)\b", q):
        return {"answer": "I'm read-only: I can't change stock, orders or records. Please use the relevant page (Inventory, Purchases, Restock) – those actions are permission-checked and audited.", "source": "policy"}
    data, table, facts = None, None, ""
    if re.search(r"expir", q) and re.search(r"next month|following month", q):
        first = (t.replace(day=1) + dt.timedelta(days=32)).replace(day=1)
        last = (first + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
        rows = [r for r in expiry_risk(db)["batches"] if first.isoformat() <= r["expiry_date"] <= last.isoformat()]
        from backend.models import Batch
        rows = [{"Medicine": b.medicine.name, "Batch": b.batch_number, "Expiry": b.expiry_date.isoformat(), "Qty": b.available_qty}
                for b in db.scalars(select(Batch).where(Batch.available_qty > 0, Batch.expiry_date >= first, Batch.expiry_date <= last).order_by(Batch.expiry_date))]
        facts = f"{len(rows)} batch(es) with stock expire in {first:%B %Y}."
        table = _table(pd.DataFrame(rows))
    elif re.search(r"expir|expired|expiry", q) and re.search(r"risk|exposure|loss|value", q):
        if not finance_ok: return _denied()
        e = expiry_risk(db)
        facts = (f"Estimated exposure (purchase cost of stock in {', '.join(e['risk_classes'])} classes): Rs. {e['exposure']['at_risk_value']:,.2f} across {e['exposure']['at_risk_units']} units. "
                 f"Expired/recalled stock still on hand: Rs. {e['exposure']['expired_or_recalled_value_on_hand']:,.2f}. Realized write-off losses to date: Rs. {e['realized_loss']['value']:,.2f}. These are estimates/exposure, not necessarily losses.")
        table = _table(pd.DataFrame([{"Medicine": r["medicine"], "Batch": r["batch_number"], "Expiry": r["expiry_date"], "Qty": r["quantity"], "Exposure": r["exposure_value"]} for r in e["batches"]]))
    elif re.search(r"expir", q):
        days = int(m.group(1)) if (m := re.search(r"(\d+)\s*days?", q)) else 30
        from backend.models import Batch
        rows = [{"Medicine": b.medicine.name, "Batch": b.batch_number, "Expiry": b.expiry_date.isoformat(), "Qty": b.available_qty}
                for b in db.scalars(select(Batch).where(Batch.available_qty > 0, Batch.expiry_date <= t + dt.timedelta(days=days)).order_by(Batch.expiry_date))]
        facts = f"{len(rows)} batch(es) with stock are expired or expire within {days} days."
        table = _table(pd.DataFrame(rows))
    elif re.search(r"out of stock|out-of-stock|no stock", q):
        st = stock_summary(db)
        rows = [{"Medicine": m.name} for m in db.scalars(select(Medicine).where(Medicine.is_archived == False)) if st.get(m.id, {}).get("sellable", 0) == 0]  # noqa
        facts, table = f"{len(rows)} medicine(s) have no sellable stock.", _table(pd.DataFrame(rows))
    elif re.search(r"low.?stock|running low", q):
        st = stock_summary(db)
        rows = [{"Medicine": m.name, "Sellable": st.get(m.id, {}).get("sellable", 0), "Minimum": m.min_stock} for m in db.scalars(select(Medicine).where(Medicine.is_archived == False))  # noqa
                if 0 < st.get(m.id, {}).get("sellable", 0) <= m.min_stock]
        facts, table = f"{len(rows)} medicine(s) are at or below their minimum stock level.", _table(pd.DataFrame(rows))
    elif re.search(r"restock|reorder|need.*order|should.*order", q):
        rows = [{"Medicine": r["medicine"], "Stock": r["current_stock"], "Reorder point": r["reorder_point"], "Order qty": r["recommended_qty"], "Supplier": r["supplier"], "Est. cost": r["estimated_cost"]} for r in compute_restock(db)]
        facts, table = f"{len(rows)} medicine(s) need restocking according to the Smart Restock analysis (reorder point and pending orders considered).", _table(pd.DataFrame(rows))
    elif re.search(r"supplier", q) and re.search(r"best|deliver|perform|reliab|punctual", q):
        sc = sorted([v for v in supplier_scores(db).values() if v["score"] is not None], key=lambda v: -(v["components"]["punctuality"] or 0))
        rows = [{"Supplier": v["supplier"], "Punctuality %": v["components"]["punctuality"], "Overall score": v["score"], "Receipts": v["receipts"]} for v in sc]
        facts = (f"Best delivery punctuality: {sc[0]['supplier']} ({sc[0]['components']['punctuality']}% on time)." if sc and sc[0]["components"]["punctuality"] is not None else "Not enough delivery history to rank suppliers yet.")
        table = _table(pd.DataFrame(rows))
    elif re.search(r"profit|margin", q):
        if not finance_ok: return _denied()
        sp = sales_profit(db, t - dt.timedelta(days=29), t)
        facts = f"Top medicines by gross profit in the last 30 days (total gross profit Rs. {sp['totals']['gross_profit']:,.2f})." if sp["by_medicine"] else "No sales in the last 30 days."
        table = _table(pd.DataFrame([{"Medicine": r["medicine"], "Units": r["units"], "Revenue": r["revenue"], "Profit": r["profit"]} for r in sp["by_medicine"][:10]]))
    elif re.search(r"sales|revenue|sold|turnover", q):
        if not finance_ok: return _denied()
        if re.search(r"today", q): s, label = t, "today"
        else: s, label = t.replace(day=1), t.strftime("%B %Y")
        sp = sales_profit(db, s, t)
        facts = f"Net sales {label}: Rs. {sp['totals']['revenue']:,.2f} from {sp['totals']['invoices']} invoice(s), {sp['totals']['units_sold']} units (returns netted off)."
    elif re.search(r"top|best.?sell|most sold", q):
        sp = sales_profit(db, t - dt.timedelta(days=29), t)
        facts = "Best-selling medicines in the last 30 days."
        table = _table(pd.DataFrame([{"Medicine": r["medicine"], "Units": r["units"]} for r in sp["best_sellers"]]))
    else:
        return {"answer": "I can answer questions such as: which medicines expire next month? · which medicines are out of stock? · which need restocking? · which supplier has the best delivery performance? · what are this month's total sales? · which medicines have the highest profit? · how much inventory value is at expiry risk?", "source": "help"}
    out = {"answer": facts, "table": table, "source": "database"}
    llm = _rephrase(question, facts, table)
    if llm:
        out["answer"], out["source"] = llm, "database+llm"
    return out


def _denied():
    return {"answer": "Financial information is available to pharmacists and administrators only.", "source": "policy"}


def _rephrase(question, facts, table):
    if not settings.ANTHROPIC_API_KEY:
        return None
    try:
        r = httpx.post("https://api.anthropic.com/v1/messages", timeout=20,
                       headers={"x-api-key": settings.ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                       json={"model": settings.ANTHROPIC_MODEL, "max_tokens": 400,
                             "system": "You are a pharmacy inventory data assistant. Answer ONLY from the verified data supplied. Do not invent numbers, give medical advice, or suggest changing stock. Be concise.",
                             "messages": [{"role": "user", "content": f"Question: {question}\nVerified data: {facts}\nTable: {json.dumps(table, default=str)[:3000]}"}]})
        r.raise_for_status()
        return "".join(b.get("text", "") for b in r.json().get("content", [])).strip() or None
    except Exception:  # noqa: BLE001 – fall back to the built-in answer
        return None
