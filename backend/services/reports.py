"""CSV / PDF report builders. Every report = (title, filters, DataFrame)."""
import datetime as dt
import io

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.analytics.expiry_risk import expiry_risk
from backend.analytics.restock import compute_restock
from backend.analytics.sales_profit import sales_profit
from backend.analytics.scoring import supplier_scores
from backend.models import Batch, Medicine, Purchase, PurchaseItem, RecalledBatch, Sale, StockMovement, Supplier
from backend.services.inventory import stock_summary, active_recall_keys, classify_expiry
from backend.services.settings import expiry_thresholds
from backend.utils.common import day_range, now, today as _today

FINANCIAL = {"sales", "purchases", "profit", "supplier_performance", "expiry_loss"}
REPORTS = {"inventory": "Inventory Report", "expiry": "Expiry Report", "low_stock": "Low-Stock Report", "sales": "Sales Report",
           "purchases": "Purchase Report", "supplier_performance": "Supplier Performance Report", "profit": "Profit Report",
           "expiry_loss": "Expiry Loss Report", "stock_movements": "Stock Movement Report", "recalls": "Recall Report"}


def build(db: Session, name: str, start: dt.date, end: dt.date) -> pd.DataFrame:
    th = expiry_thresholds(db)
    t = _today()
    if name == "inventory":
        st = stock_summary(db)
        rows = [{"Medicine": m.name, "Strength": m.strength, "Form": m.dosage_form, "Category": m.category.name if m.category else "", "Total stock": st.get(m.id, {}).get("physical", 0),
                 "Sellable": st.get(m.id, {}).get("sellable", 0), "Min level": m.min_stock, "Reorder level": m.reorder_level} for m in db.scalars(select(Medicine).where(Medicine.is_archived == False).order_by(Medicine.name))]  # noqa
    elif name == "expiry":
        rows = [{"Medicine": b.medicine.name, "Batch": b.batch_number, "Expiry": b.expiry_date, "Days left": (b.expiry_date - t).days, "Class": classify_expiry(b.expiry_date, t, th),
                 "Qty": b.available_qty, "Cost value": round(b.available_qty * b.purchase_price, 2)} for b in db.scalars(select(Batch).where(Batch.available_qty > 0).order_by(Batch.expiry_date))
                if classify_expiry(b.expiry_date, t, th) != "safe"]
    elif name == "low_stock":
        st = stock_summary(db)
        rows = [{"Medicine": m.name, "Sellable": st.get(m.id, {}).get("sellable", 0), "Min level": m.min_stock, "Status": "OUT" if st.get(m.id, {}).get("sellable", 0) == 0 else "LOW"}
                for m in db.scalars(select(Medicine).where(Medicine.is_archived == False)) if st.get(m.id, {}).get("sellable", 0) <= m.min_stock]  # noqa
    elif name == "sales":
        lo, hi = day_range(start, end)
        rows = [{"Invoice": s.invoice_number, "Date": s.sale_date.strftime("%Y-%m-%d %H:%M"), "Customer": s.customer_name, "Items": len(s.items), "Subtotal": s.subtotal,
                 "Discount": s.discount_amount, "Total": s.total, "Returned": s.returned_total, "Net": round(s.total - s.returned_total, 2)}
                for s in db.scalars(select(Sale).where(Sale.sale_date >= lo, Sale.sale_date < hi).order_by(Sale.sale_date))]
    elif name == "purchases":
        rows = [{"Date": p.received_date, "Invoice": p.invoice_number, "Supplier": db.get(Supplier, p.supplier_id).name, "Medicine": i.medicine.name, "Batch": i.batch_number,
                 "Qty": i.quantity, "Rejected": i.rejected_qty, "Unit price": i.unit_price, "Line cost": round(i.quantity * i.unit_price, 2)}
                for p in db.scalars(select(Purchase).where(Purchase.received_date >= start, Purchase.received_date <= end).order_by(Purchase.received_date)) for i in p.items]
    elif name == "supplier_performance":
        rows = [{"Supplier": v["supplier"], "Score": v["score"], **{k.title(): c for k, c in v["components"].items()}, "Receipts": v["receipts"], "Confidence": v["confidence"]} for v in supplier_scores(db).values()]
    elif name == "profit":
        sp = sales_profit(db, start, end)
        rows = [{"Medicine": r["medicine"], "Units": r["units"], "Revenue": r["revenue"], "Cost": r["cost"], "Profit": r["profit"], "Margin %": r["margin_pct"]} for r in sp["by_medicine"]]
    elif name == "expiry_loss":
        er = expiry_risk(db)
        rows = [{"Medicine": r["medicine"], "Batch": r["batch_number"], "Expiry": r["expiry_date"], "Class": r["class"], "Qty": r["quantity"], "Exposure (cost)": r["exposure_value"],
                 "Est. unsold units": r["estimated_unsold_units"], "Est. loss": r["estimated_loss"]} for r in er["batches"]]
    elif name == "stock_movements":
        lo, hi = day_range(start, end)
        rows = [{"When": m.created_at.strftime("%Y-%m-%d %H:%M"), "Medicine": db.get(Medicine, m.medicine_id).name, "Batch id": m.batch_id, "Type": m.movement_type, "Qty": m.quantity, "Reason": m.reason}
                for m in db.scalars(select(StockMovement).where(StockMovement.created_at >= lo, StockMovement.created_at < hi).order_by(StockMovement.id))]
    elif name == "recalls":
        rows = [{"Medicine": r.medicine.name, "Batch": r.batch_number, "Severity": r.severity, "Recalled on": r.recalled_on, "Status": r.status, "Reason": r.reason,
                 "Units on hand": sum(b.available_qty for b in db.scalars(select(Batch).where(Batch.medicine_id == r.medicine_id, Batch.batch_number == r.batch_number)))}
                for r in db.scalars(select(RecalledBatch).order_by(RecalledBatch.id.desc()))]
    else:
        raise KeyError(name)
    return pd.DataFrame(rows)


def to_csv(title: str, filters: str, df: pd.DataFrame) -> bytes:
    head = f"# {title}\n# Generated: {now():%Y-%m-%d %H:%M}\n# Filters: {filters}\n"
    return (head + df.to_csv(index=False)).encode("utf-8-sig")


def _pdf_doc(buf, landscape_mode=True):
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.platypus import SimpleDocTemplate
    return SimpleDocTemplate(buf, pagesize=landscape(A4) if landscape_mode else A4, leftMargin=28, rightMargin=28, topMargin=28, bottomMargin=28)


def to_pdf(title: str, filters: str, df: pd.DataFrame, pharmacy: str = "PharmaTrack") -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle
    buf = io.BytesIO()
    doc = _pdf_doc(buf)
    st = getSampleStyleSheet()
    cell = st["BodyText"].clone("cell", fontSize=7, leading=9)
    story = [Paragraph(f"<b>{pharmacy}</b> — {title}", st["Title"]),
             Paragraph(f"Generated {now():%Y-%m-%d %H:%M} &nbsp;|&nbsp; Filters: {filters} &nbsp;|&nbsp; Rows: {len(df)}", st["Normal"]), Spacer(1, 10)]
    if df.empty:
        story.append(Paragraph("No records match the selected filters.", st["Normal"]))
    else:
        capped = df.head(1500)
        data = [[Paragraph(f"<b>{c}</b>", cell) for c in capped.columns]] + [[Paragraph("" if pd.isna(v) else str(v), cell) for v in r] for r in capped.itertuples(index=False)]
        tbl = Table(data, repeatRows=1)
        tbl.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#d9e6f2")), ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                                 ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f6f8fa")]), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.append(tbl)
        if len(df) > 1500:
            story.append(Paragraph(f"Showing first 1500 of {len(df)} rows – export CSV for the full data set.", st["Italic"]))
    doc.build(story)
    return buf.getvalue()


def invoice_pdf(sale: dict, pharmacy: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=36)
    st = getSampleStyleSheet()
    story = [Paragraph(f"<b>{pharmacy.get('name', 'PharmaTrack Pharmacy')}</b>", st["Title"]),
             Paragraph(f"{pharmacy.get('address', '')} {('GSTIN: ' + pharmacy['gstin']) if pharmacy.get('gstin') else ''}", st["Normal"]), Spacer(1, 8),
             Paragraph(f"<b>Invoice:</b> {sale['invoice_number']} &nbsp;&nbsp; <b>Date:</b> {sale['sale_date']} &nbsp;&nbsp; <b>Customer:</b> {sale['customer_name'] or 'Walk-in'}", st["Normal"]), Spacer(1, 10)]
    data = [["Medicine", "Batch", "Expiry", "Qty", "Rate (Rs.)", "Amount (Rs.)"]] + [[f"{i['medicine']} {i['strength']}", i["batch_number"], i["expiry_date"], i["quantity"], f"{i['unit_price']:.2f}", f"{i['line_total']:.2f}"] for i in sale["items"]]
    data += [["", "", "", "", "Subtotal", f"{sale['subtotal']:.2f}"], ["", "", "", "", f"Discount ({sale['discount_percent']}%)", f"-{sale['discount_amount']:.2f}"], ["", "", "", "", "TOTAL", f"{sale['total']:.2f}"]]
    t = Table(data, repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0b2545")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("GRID", (0, 0), (-1, len(sale["items"])), 0.25, colors.grey),
                           ("FONTNAME", (4, -1), (-1, -1), "Helvetica-Bold"), ("ALIGN", (3, 1), (-1, -1), "RIGHT")]))
    story += [t, Spacer(1, 14), Paragraph("Medicines once sold are returnable only as per pharmacy policy and applicable regulations. Thank you.", st["Italic"])]
    doc.build(story)
    return buf.getvalue()
