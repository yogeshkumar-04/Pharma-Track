"""Pydantic request schemas (every input is validated here)."""
import datetime as dt
import re
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

RoleName = Literal["admin", "pharmacist", "inventory_staff"]


def _strong(p: str) -> str:
    if len(p) < 8 or len(p) > 64 or not re.search(r"[A-Za-z]", p) or not re.search(r"\d", p):
        raise ValueError("Password must be 8-64 characters and contain letters and digits")
    return p


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=128)


class PasswordChange(BaseModel):
    current_password: str
    new_password: str
    _v = field_validator("new_password")(_strong)


class ProfileUpdate(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_.-]+$")
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str
    role: RoleName
    branch_id: int = 1
    _v = field_validator("password")(_strong)


class UserUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    email: Optional[EmailStr] = None
    role: Optional[RoleName] = None
    is_active: Optional[bool] = None
    new_password: Optional[str] = None

    @field_validator("new_password")
    @classmethod
    def _pw(cls, v):
        return _strong(v) if v else v


class MedicineIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    generic_name: str = Field(default="", max_length=160)
    brand_name: str = Field(default="", max_length=160)
    category_id: Optional[int] = None
    manufacturer: str = Field(default="", max_length=160)
    dosage_form: str = Field(default="", max_length=60)
    strength: str = Field(default="", max_length=60)
    unit: str = Field(default="unit", max_length=30)
    barcode: Optional[str] = Field(default=None, max_length=64)
    description: str = Field(default="", max_length=2000)
    min_stock: int = Field(default=0, ge=0, le=1_000_000)
    reorder_level: int = Field(default=0, ge=0, le=1_000_000)

    @field_validator("name", "generic_name", "brand_name", "manufacturer", "dosage_form", "strength", "unit")
    @classmethod
    def _strip(cls, v):
        return v.strip()

    @field_validator("barcode")
    @classmethod
    def _bc(cls, v):
        v = (v or "").strip()
        return v or None


class CategoryIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)


class BatchIn(BaseModel):
    medicine_id: int
    batch_number: str = Field(min_length=1, max_length=60)
    supplier_id: Optional[int] = None
    branch_id: int = 1
    mfg_date: Optional[dt.date] = None
    expiry_date: dt.date
    purchase_price: float = Field(ge=0, le=10_000_000)
    selling_price: float = Field(ge=0, le=10_000_000)
    quantity: int = Field(gt=0, le=10_000_000)
    received_date: Optional[dt.date] = None

    @model_validator(mode="after")
    def _dates(self):
        if self.mfg_date and self.mfg_date >= self.expiry_date:
            raise ValueError("Manufacturing date must be before expiry date")
        return self


class BatchUpdate(BaseModel):
    selling_price: Optional[float] = Field(default=None, ge=0)
    purchase_price: Optional[float] = Field(default=None, ge=0)
    mfg_date: Optional[dt.date] = None
    expiry_date: Optional[dt.date] = None
    supplier_id: Optional[int] = None


class AdjustIn(BaseModel):
    delta: int = Field(ge=-10_000_000, le=10_000_000)
    reason: str = Field(min_length=3, max_length=300)

    @field_validator("delta")
    @classmethod
    def _nonzero(cls, v):
        if v == 0:
            raise ValueError("Adjustment must not be zero")
        return v


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


class SupplierIn(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    contact_person: str = Field(default="", max_length=120)
    phone: str = Field(default="", max_length=40, pattern=r"^[0-9+()\-\s]*$")
    email: str = Field(default="", max_length=160)
    address: str = Field(default="", max_length=300)
    gstin: str = Field(default="", max_length=20)
    categories: str = Field(default="", max_length=300)
    payment_terms: str = Field(default="", max_length=120)
    rating: Optional[float] = Field(default=None, ge=1, le=5)
    is_active: bool = True

    @field_validator("gstin")
    @classmethod
    def _gst(cls, v):
        v = v.strip().upper()
        if v and not re.fullmatch(r"[0-9A-Z]{15}", v):
            raise ValueError("GSTIN must be 15 alphanumeric characters")
        return v

    @field_validator("email")
    @classmethod
    def _em(cls, v):
        v = v.strip()
        if v and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
            raise ValueError("Invalid email address")
        return v


class SupplierMedicineIn(BaseModel):
    medicine_id: int
    unit_price: float = Field(ge=0)
    lead_time_days: int = Field(default=7, ge=0, le=365)


class POItemIn(BaseModel):
    medicine_id: int
    quantity: int = Field(gt=0, le=1_000_000)
    unit_price: float = Field(ge=0)


class POIn(BaseModel):
    supplier_id: int
    branch_id: int = 1
    expected_date: Optional[dt.date] = None
    notes: str = Field(default="", max_length=1000)
    items: list[POItemIn] = Field(min_length=1, max_length=200)


class ReceiveItemIn(BaseModel):
    po_item_id: int
    quantity: int = Field(ge=0, le=1_000_000)
    rejected_quantity: int = Field(default=0, ge=0)
    batch_number: str = Field(min_length=1, max_length=60)
    mfg_date: Optional[dt.date] = None
    expiry_date: dt.date
    selling_price: float = Field(ge=0)
    unit_price: Optional[float] = Field(default=None, ge=0)


class ReceiveIn(BaseModel):
    invoice_number: str = Field(default="", max_length=60)
    received_date: Optional[dt.date] = None
    documentation_complete: bool = True
    notes: str = Field(default="", max_length=1000)
    items: list[ReceiveItemIn] = Field(min_length=1)


class SaleItemIn(BaseModel):
    medicine_id: int
    quantity: int = Field(gt=0, le=100_000)


class SaleIn(BaseModel):
    customer_name: str = Field(default="", max_length=120)
    discount_percent: float = Field(default=0, ge=0, le=100)
    payment_method: Literal["cash", "card", "upi", "other"] = "cash"
    notes: str = Field(default="", max_length=500)
    items: list[SaleItemIn] = Field(min_length=1, max_length=100)
    branch_id: int = 1


class ReturnItemIn(BaseModel):
    sale_item_id: int
    quantity: int = Field(gt=0)


class ReturnIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)
    items: list[ReturnItemIn] = Field(min_length=1)


class RecallIn(BaseModel):
    medicine_id: int
    batch_number: str = Field(min_length=1, max_length=60)
    reason: str = Field(min_length=3, max_length=1000)
    severity: Literal["class_i", "class_ii", "class_iii"] = "class_ii"
    recalled_on: Optional[dt.date] = None
    notes: str = Field(default="", max_length=1000)


class RecallAction(BaseModel):
    note: str = Field(min_length=3, max_length=500)


class RestockApproveItem(BaseModel):
    medicine_id: int
    supplier_id: int
    quantity: int = Field(gt=0, le=1_000_000)
    unit_price: Optional[float] = Field(default=None, ge=0)


class RestockApproveIn(BaseModel):
    items: list[RestockApproveItem] = Field(min_length=1)


class SettingIn(BaseModel):
    value: dict


class AssistantIn(BaseModel):
    question: str = Field(min_length=2, max_length=500)


class BranchIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    code: str = Field(min_length=2, max_length=20, pattern=r"^[A-Za-z0-9_-]+$")
    address: str = Field(default="", max_length=300)
    is_active: bool = True
