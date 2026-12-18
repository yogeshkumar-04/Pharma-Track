import io

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.auth import ADMIN, CLINICAL, PHARMACIST, require_roles
from backend.database import get_db
from backend.models import Sale, User
from backend.schemas import ReturnIn, SaleIn, SaleItemIn
from backend.services import sales as svc
from backend.services.settings import get_setting
from backend.utils.common import day_range

router = APIRouter(prefix="/api/sales", tags=["Sales"])
pharm = Depends(require_roles(ADMIN, PHARMACIST))


def sale_dict(s: Sale):
    return {"id": s.id, "invoice_number": s.invoice_number, "customer_name": s.customer_name, "sale_date": s.sale_date.isoformat(sep=" "), "subtotal": s.subtotal,
            "discount_percent": s.discount_percent, "discount_amount": s.discount_amount, "total": s.total, "returned_total": s.returned_total,
            "net_total": round(s.total - s.returned_total, 2), "payment_method": s.payment_method, "branch_id": s.branch_id,
            "items": [{"id": i.id, "medicine_id": i.medicine_id, "medicine": i.medicine.name, "strength": i.medicine.strength, "batch_number": i.batch.batch_number,
                       "expiry_date": i.batch.expiry_date.isoformat(), "quantity": i.quantity, "returned_qty": i.returned_qty, "unit_price": i.unit_price,
                       "line_total": round(i.quantity * i.unit_price, 2)} for i in s.items]}


@router.get("/settings", dependencies=[pharm])
def sales_settings(db: Session = Depends(get_db)):
    return get_setting(db, "sales")


@router.post("/preview", dependencies=[pharm])
def preview(items: list[SaleItemIn], branch_id: int = 1, db: Session = Depends(get_db)):
    plan = svc.preview(db, items, branch_id)
    return {"lines": plan, "subtotal": round(sum(a["line_total"] for l in plan for a in l["allocations"]), 2)}


@router.post("", status_code=201)
def create_sale(data: SaleIn, request: Request, user: User = pharm, db: Session = Depends(get_db)):
    return sale_dict(svc.create_sale(db, user, data, ip=request.client.host if request.client else ""))


@router.get("", dependencies=[pharm])
def list_sales(start: str | None = None, end: str | None = None, search: str = "", limit: int = 200, db: Session = Depends(get_db)):
    import datetime as dt
    q = select(Sale).order_by(Sale.id.desc()).limit(min(limit, 1000))
    if start: q = q.where(Sale.sale_date >= dt.datetime.combine(dt.date.fromisoformat(start), dt.time.min))
    if end: q = q.where(Sale.sale_date < day_range(dt.date.fromisoformat(end), dt.date.fromisoformat(end))[1])
    if search: q = q.where(Sale.invoice_number.ilike(f"%{search}%") | Sale.customer_name.ilike(f"%{search}%"))
    return [{k: v for k, v in sale_dict(s).items() if k != "items"} | {"item_count": len(s.items)} for s in db.scalars(q)]


@router.get("/{sid}", dependencies=[pharm])
def get_sale(sid: int, db: Session = Depends(get_db)):
    s = db.get(Sale, sid)
    if not s:
        raise HTTPException(404, "Sale not found")
    return sale_dict(s)


@router.post("/{sid}/return")
def return_items(sid: int, data: ReturnIn, request: Request, user: User = pharm, db: Session = Depends(get_db)):
    return svc.return_sale(db, user, sid, data, ip=request.client.host if request.client else "")


@router.get("/{sid}/invoice.pdf", dependencies=[pharm])
def invoice_pdf(sid: int, db: Session = Depends(get_db)):
    from backend.services.reports import invoice_pdf as build
    s = db.get(Sale, sid)
    if not s:
        raise HTTPException(404, "Sale not found")
    return Response(build(sale_dict(s), get_setting(db, "pharmacy")), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename={s.invoice_number}.pdf"})
