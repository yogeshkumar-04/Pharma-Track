"""Pandas DataFrame builders shared by every analytics module (single source of truth)."""
import datetime as dt

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models import Batch, Medicine, MedicineCategory, Sale, SaleItem, StockMovement
from backend.utils.common import day_range

SALE_COLS = ["sale_id", "sale_date", "branch_id", "discount_percent", "medicine_id", "batch_id", "quantity", "returned_qty",
             "unit_price", "unit_cost", "medicine", "category_id", "category", "supplier_id"]


def sales_frame(db: Session, start: dt.date | None = None, end: dt.date | None = None, branch_id=None, medicine_id=None,
                category_id=None, supplier_id=None) -> pd.DataFrame:
    q = (select(Sale.id.label("sale_id"), Sale.sale_date, Sale.branch_id, Sale.discount_percent, SaleItem.medicine_id, SaleItem.batch_id,
                SaleItem.quantity, SaleItem.returned_qty, SaleItem.unit_price, SaleItem.unit_cost, Medicine.name.label("medicine"),
                Medicine.category_id, MedicineCategory.name.label("category"), Batch.supplier_id)
         .join(SaleItem, SaleItem.sale_id == Sale.id).join(Medicine, Medicine.id == SaleItem.medicine_id)
         .join(Batch, Batch.id == SaleItem.batch_id).outerjoin(MedicineCategory, MedicineCategory.id == Medicine.category_id))
    if start:
        q = q.where(Sale.sale_date >= day_range(start, start)[0])
    if end:
        q = q.where(Sale.sale_date < day_range(end, end)[1])
    for col, val in ((Sale.branch_id, branch_id), (SaleItem.medicine_id, medicine_id), (Medicine.category_id, category_id), (Batch.supplier_id, supplier_id)):
        if val:
            q = q.where(col == val)
    rows = db.execute(q).all()
    df = pd.DataFrame(rows, columns=SALE_COLS) if rows else pd.DataFrame(columns=SALE_COLS)
    if df.empty:
        for c in ("net_qty", "revenue", "cost", "profit"):
            df[c] = pd.Series(dtype=float)
        df["day"] = pd.Series(dtype="datetime64[ns]")
        return df
    df["sale_date"] = pd.to_datetime(df["sale_date"])
    df["day"] = df["sale_date"].dt.normalize()
    df["net_qty"] = df["quantity"] - df["returned_qty"]
    df["revenue"] = df["net_qty"] * df["unit_price"] * (1 - df["discount_percent"] / 100)
    df["cost"] = df["net_qty"] * df["unit_cost"]
    df["profit"] = df["revenue"] - df["cost"]
    return df


def batch_qty_at(db: Session, as_of: dt.date, branch_id=None) -> pd.DataFrame:
    """Reconstruct per-batch quantity on a past date from the stock-movement ledger."""
    cutoff = day_range(as_of, as_of)[1]
    after = dict(db.execute(select(StockMovement.batch_id, func.sum(StockMovement.quantity))
                            .where(StockMovement.created_at >= cutoff, StockMovement.batch_id.is_not(None))
                            .group_by(StockMovement.batch_id)).all())
    q = select(Batch.id, Batch.medicine_id, Batch.supplier_id, Batch.batch_number, Batch.expiry_date, Batch.status,
               Batch.purchase_price, Batch.selling_price, Batch.available_qty, Batch.branch_id)
    if branch_id:
        q = q.where(Batch.branch_id == branch_id)
    df = pd.DataFrame(db.execute(q).all(), columns=["batch_id", "medicine_id", "supplier_id", "batch_number", "expiry_date", "status",
                                                    "purchase_price", "selling_price", "available_qty", "branch_id"])
    if df.empty:
        df["qty"] = []
        return df
    df["qty"] = (df["available_qty"] - df["batch_id"].map(after).fillna(0)).clip(lower=0).astype(int)
    return df[df["qty"] > 0].reset_index(drop=True)


def inventory_value_at(db: Session, as_of: dt.date, branch_id=None) -> float:
    df = batch_qty_at(db, as_of, branch_id)
    return float((df["qty"] * df["purchase_price"]).sum()) if not df.empty else 0.0


def period_resample(daily: pd.DataFrame, rule: str) -> pd.DataFrame:
    if daily.empty:
        return daily
    return daily.resample(rule).sum()


def iso_index(df: pd.DataFrame):
    return [i.date().isoformat() for i in df.index]
