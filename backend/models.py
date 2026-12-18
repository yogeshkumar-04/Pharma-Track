"""Relational schema (21+ tables). Written to be PostgreSQL compatible.
Money is stored as Float rounded to 2 dp; switch to Numeric(12,2) for strict accounting."""
from __future__ import annotations

import datetime as dt
from typing import Optional

from sqlalchemy import (Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Index, Integer,
                        String, Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base
from backend.utils.common import now


class TS:
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now, onupdate=now)


class Role(Base):
    __tablename__ = "roles"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(30), unique=True)
    description: Mapped[str] = mapped_column(String(200), default="")


class Branch(Base, TS):
    __tablename__ = "branches"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    code: Mapped[str] = mapped_column(String(20), unique=True)
    address: Mapped[str] = mapped_column(String(300), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class User(Base, TS):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(160), unique=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    role_id: Mapped[int] = mapped_column(ForeignKey("roles.id"))
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_login: Mapped[Optional[dt.datetime]] = mapped_column(DateTime, nullable=True)
    role: Mapped[Role] = relationship()


class MedicineCategory(Base):
    __tablename__ = "medicine_categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)


class Medicine(Base, TS):
    __tablename__ = "medicines"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160), index=True)
    generic_name: Mapped[str] = mapped_column(String(160), default="")
    brand_name: Mapped[str] = mapped_column(String(160), default="")
    category_id: Mapped[Optional[int]] = mapped_column(ForeignKey("medicine_categories.id"), nullable=True)
    manufacturer: Mapped[str] = mapped_column(String(160), default="")
    dosage_form: Mapped[str] = mapped_column(String(60), default="")
    strength: Mapped[str] = mapped_column(String(60), default="")
    unit: Mapped[str] = mapped_column(String(30), default="unit")
    barcode: Mapped[Optional[str]] = mapped_column(String(64), unique=True, nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    min_stock: Mapped[int] = mapped_column(Integer, default=0)
    reorder_level: Mapped[int] = mapped_column(Integer, default=0)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False)
    category: Mapped[Optional[MedicineCategory]] = relationship()
    __table_args__ = (
        UniqueConstraint("name", "strength", "dosage_form", "manufacturer", name="uq_medicine_identity"),
        CheckConstraint("min_stock >= 0", name="ck_med_min"),
        CheckConstraint("reorder_level >= 0", name="ck_med_reorder"),
    )


class Supplier(Base, TS):
    __tablename__ = "suppliers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160), unique=True)
    contact_person: Mapped[str] = mapped_column(String(120), default="")
    phone: Mapped[str] = mapped_column(String(40), default="")
    email: Mapped[str] = mapped_column(String(160), default="")
    address: Mapped[str] = mapped_column(String(300), default="")
    gstin: Mapped[str] = mapped_column(String(20), default="")
    categories: Mapped[str] = mapped_column(String(300), default="")
    payment_terms: Mapped[str] = mapped_column(String(120), default="")
    rating: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # manual 1-5
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (CheckConstraint("rating IS NULL OR (rating >= 1 AND rating <= 5)", name="ck_sup_rating"),)


class SupplierMedicine(Base):
    __tablename__ = "supplier_medicines"
    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id", ondelete="CASCADE"))
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"))
    unit_price: Mapped[float] = mapped_column(Float)
    lead_time_days: Mapped[int] = mapped_column(Integer, default=7)
    __table_args__ = (UniqueConstraint("supplier_id", "medicine_id", name="uq_supplier_medicine"),
                      CheckConstraint("unit_price >= 0", name="ck_sm_price"))


class Batch(Base, TS):
    __tablename__ = "batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"))
    supplier_id: Mapped[Optional[int]] = mapped_column(ForeignKey("suppliers.id"), nullable=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), default=1)
    batch_number: Mapped[str] = mapped_column(String(60))
    mfg_date: Mapped[Optional[dt.date]] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[dt.date] = mapped_column(Date)
    purchase_price: Mapped[float] = mapped_column(Float)
    selling_price: Mapped[float] = mapped_column(Float)
    initial_qty: Mapped[int] = mapped_column(Integer)
    available_qty: Mapped[int] = mapped_column(Integer)
    received_date: Mapped[dt.date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | recalled
    medicine: Mapped[Medicine] = relationship()
    supplier: Mapped[Optional[Supplier]] = relationship()
    __table_args__ = (
        UniqueConstraint("medicine_id", "batch_number", "branch_id", name="uq_batch_identity"),
        CheckConstraint("available_qty >= 0", name="ck_batch_avail"),
        CheckConstraint("initial_qty >= 0", name="ck_batch_init"),
        CheckConstraint("purchase_price >= 0 AND selling_price >= 0", name="ck_batch_price"),
        Index("ix_batch_med_exp", "medicine_id", "expiry_date"),
        Index("ix_batch_expiry", "expiry_date"),
    )


class BranchInventory(Base):
    __tablename__ = "branch_inventory"
    id: Mapped[int] = mapped_column(primary_key=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"))
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"))
    quantity: Mapped[int] = mapped_column(Integer, default=0)  # physical units on hand, all batches
    __table_args__ = (UniqueConstraint("branch_id", "medicine_id", name="uq_branch_med"),)


class PurchaseOrder(Base, TS):
    __tablename__ = "purchase_orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    po_number: Mapped[str] = mapped_column(String(30), unique=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"))
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), default=1)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    order_date: Mapped[dt.date] = mapped_column(Date)
    expected_date: Mapped[Optional[dt.date]] = mapped_column(Date, nullable=True)
    total_cost: Mapped[float] = mapped_column(Float, default=0)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    approved_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime, nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="manual")  # manual | restock
    supplier: Mapped[Supplier] = relationship()
    items: Mapped[list["PurchaseOrderItem"]] = relationship(back_populates="po", cascade="all, delete-orphan")


class PurchaseOrderItem(Base):
    __tablename__ = "purchase_order_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    po_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id", ondelete="CASCADE"))
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"))
    quantity: Mapped[int] = mapped_column(Integer)
    received_qty: Mapped[int] = mapped_column(Integer, default=0)
    unit_price: Mapped[float] = mapped_column(Float)
    po: Mapped[PurchaseOrder] = relationship(back_populates="items")
    medicine: Mapped[Medicine] = relationship()
    __table_args__ = (CheckConstraint("quantity > 0", name="ck_poi_qty"), CheckConstraint("received_qty >= 0", name="ck_poi_recv"))


class Purchase(Base, TS):
    """A goods receipt. Stock is only ever increased through a Purchase."""
    __tablename__ = "purchases"
    id: Mapped[int] = mapped_column(primary_key=True)
    po_id: Mapped[Optional[int]] = mapped_column(ForeignKey("purchase_orders.id"), nullable=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"))
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), default=1)
    invoice_number: Mapped[str] = mapped_column(String(60), default="")
    received_date: Mapped[dt.date] = mapped_column(Date, index=True)
    expected_date: Mapped[Optional[dt.date]] = mapped_column(Date, nullable=True)
    total_cost: Mapped[float] = mapped_column(Float, default=0)
    documentation_complete: Mapped[bool] = mapped_column(Boolean, default=True)
    received_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    items: Mapped[list["PurchaseItem"]] = relationship(back_populates="purchase", cascade="all, delete-orphan")


class PurchaseItem(Base):
    __tablename__ = "purchase_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    purchase_id: Mapped[int] = mapped_column(ForeignKey("purchases.id", ondelete="CASCADE"))
    po_item_id: Mapped[Optional[int]] = mapped_column(ForeignKey("purchase_order_items.id"), nullable=True)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"))
    batch_id: Mapped[Optional[int]] = mapped_column(ForeignKey("batches.id"), nullable=True)
    batch_number: Mapped[str] = mapped_column(String(60))
    quantity: Mapped[int] = mapped_column(Integer)           # accepted into stock
    rejected_qty: Mapped[int] = mapped_column(Integer, default=0)  # damaged / wrong item, not stocked
    unit_price: Mapped[float] = mapped_column(Float)
    mfg_date: Mapped[Optional[dt.date]] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[Optional[dt.date]] = mapped_column(Date, nullable=True)
    purchase: Mapped[Purchase] = relationship(back_populates="items")
    medicine: Mapped[Medicine] = relationship()


class Sale(Base, TS):
    __tablename__ = "sales"
    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_number: Mapped[str] = mapped_column(String(40), unique=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), default=1)
    customer_name: Mapped[str] = mapped_column(String(120), default="")
    sold_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    sale_date: Mapped[dt.datetime] = mapped_column(DateTime, default=now, index=True)
    subtotal: Mapped[float] = mapped_column(Float, default=0)
    discount_percent: Mapped[float] = mapped_column(Float, default=0)
    discount_amount: Mapped[float] = mapped_column(Float, default=0)
    total: Mapped[float] = mapped_column(Float, default=0)
    returned_total: Mapped[float] = mapped_column(Float, default=0)
    payment_method: Mapped[str] = mapped_column(String(20), default="cash")
    notes: Mapped[str] = mapped_column(Text, default="")
    items: Mapped[list["SaleItem"]] = relationship(back_populates="sale", cascade="all, delete-orphan")
    __table_args__ = (CheckConstraint("discount_percent >= 0 AND discount_percent <= 100", name="ck_sale_disc"),)


class SaleItem(Base):
    __tablename__ = "sale_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    sale_id: Mapped[int] = mapped_column(ForeignKey("sales.id", ondelete="CASCADE"))
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), index=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"))
    quantity: Mapped[int] = mapped_column(Integer)
    returned_qty: Mapped[int] = mapped_column(Integer, default=0)
    unit_price: Mapped[float] = mapped_column(Float)
    unit_cost: Mapped[float] = mapped_column(Float)
    sale: Mapped[Sale] = relationship(back_populates="items")
    medicine: Mapped[Medicine] = relationship()
    batch: Mapped[Batch] = relationship()
    __table_args__ = (CheckConstraint("quantity > 0", name="ck_si_qty"),
                      CheckConstraint("returned_qty >= 0 AND returned_qty <= quantity", name="ck_si_ret"))


class StockMovement(Base):
    __tablename__ = "stock_movements"
    id: Mapped[int] = mapped_column(primary_key=True)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"), index=True)
    batch_id: Mapped[Optional[int]] = mapped_column(ForeignKey("batches.id"), nullable=True, index=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), default=1)
    movement_type: Mapped[str] = mapped_column(String(30))  # purchase|sale|return|adjustment|expiry_writeoff
    quantity: Mapped[int] = mapped_column(Integer)           # signed
    reason: Mapped[str] = mapped_column(String(300), default="")
    reference_type: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    reference_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now, index=True)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(primary_key=True)
    alert_type: Mapped[str] = mapped_column(String(30), index=True)
    severity: Mapped[str] = mapped_column(String(10))  # info | warning | critical
    title: Mapped[str] = mapped_column(String(200))
    message: Mapped[str] = mapped_column(Text, default="")
    medicine_id: Mapped[Optional[int]] = mapped_column(ForeignKey("medicines.id"), nullable=True)
    batch_id: Mapped[Optional[int]] = mapped_column(ForeignKey("batches.id"), nullable=True)
    supplier_id: Mapped[Optional[int]] = mapped_column(ForeignKey("suppliers.id"), nullable=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), default=1)
    dedupe_key: Mapped[str] = mapped_column(String(120), index=True)
    status: Mapped[str] = mapped_column(String(10), default="active", index=True)  # active|read|resolved
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    read_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime, nullable=True)
    resolved_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime, nullable=True)
    resolved_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    resolution_note: Mapped[str] = mapped_column(String(200), default="")


class RecalledBatch(Base):
    __tablename__ = "recalled_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    medicine_id: Mapped[int] = mapped_column(ForeignKey("medicines.id"))
    batch_number: Mapped[str] = mapped_column(String(60), index=True)
    reason: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(20), default="class_ii")
    recalled_on: Mapped[dt.date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10), default="active")  # active | closed
    registered_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    closed_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
    medicine: Mapped[Medicine] = relationship()


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(60), index=True)
    entity: Mapped[str] = mapped_column(String(40), index=True)
    entity_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    details: Mapped[str] = mapped_column(Text, default="")
    ip_address: Mapped[str] = mapped_column(String(45), default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now, index=True)
    user: Mapped[Optional[User]] = relationship()


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)  # NULL = everyone
    title: Mapped[str] = mapped_column(String(200))
    message: Mapped[str] = mapped_column(Text, default="")
    severity: Mapped[str] = mapped_column(String(10), default="info")
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)


class SystemSetting(Base):
    __tablename__ = "system_settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(60), unique=True)
    value: Mapped[str] = mapped_column(Text)  # JSON
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now, onupdate=now)


class ScoreSnapshot(Base):
    __tablename__ = "score_snapshots"
    id: Mapped[int] = mapped_column(primary_key=True)
    period: Mapped[str] = mapped_column(String(7), unique=True)  # YYYY-MM
    as_of: Mapped[dt.date] = mapped_column(Date)
    overall: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    components: Mapped[str] = mapped_column(Text, default="{}")  # JSON
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now)
