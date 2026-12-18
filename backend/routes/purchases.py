from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.auth import ADMIN, ALL_ROLES, CLINICAL, PHARMACIST, require_roles
from backend.database import get_db
from backend.models import Purchase, PurchaseOrder, User
from backend.schemas import POIn, ReceiveIn
from backend.services import purchasing
from backend.utils.serializers import po_dict

router = APIRouter(prefix="/api/purchase-orders", tags=["Purchasing"])
anyone = Depends(require_roles(*ALL_ROLES))
approvers = Depends(require_roles(ADMIN, PHARMACIST))
ip = lambda r: r.client.host if r.client else ""  # noqa: E731


def _get(db, pid):
    po = db.get(PurchaseOrder, pid)
    if not po:
        raise HTTPException(404, "Purchase order not found")
    return po


@router.get("", dependencies=[anyone])
def list_pos(status: str | None = None, supplier_id: int | None = None, db: Session = Depends(get_db)):
    q = select(PurchaseOrder).order_by(PurchaseOrder.id.desc())
    if status: q = q.where(PurchaseOrder.status == status)
    if supplier_id: q = q.where(PurchaseOrder.supplier_id == supplier_id)
    return [po_dict(p, full=False) for p in db.scalars(q)]


@router.post("", status_code=201)
def create(data: POIn, request: Request, user: User = Depends(require_roles(*ALL_ROLES)), db: Session = Depends(get_db)):
    po = purchasing.create_po(db, user, data, ip=ip(request))
    db.commit()
    return po_dict(po)


@router.get("/receipts", dependencies=[anyone])
def receipts(db: Session = Depends(get_db)):
    out = []
    for p in db.scalars(select(Purchase).order_by(Purchase.id.desc()).limit(200)):
        out.append({"id": p.id, "po_id": p.po_id, "supplier_id": p.supplier_id, "invoice_number": p.invoice_number, "received_date": p.received_date.isoformat(),
                    "total_cost": p.total_cost, "documentation_complete": p.documentation_complete,
                    "items": [{"medicine": i.medicine.name, "batch_number": i.batch_number, "quantity": i.quantity, "rejected": i.rejected_qty, "unit_price": i.unit_price} for i in p.items]})
    return out


@router.get("/{pid}", dependencies=[anyone])
def get_po(pid: int, db: Session = Depends(get_db)):
    return po_dict(_get(db, pid))


@router.put("/{pid}")
def edit_draft(pid: int, data: POIn, request: Request, user: User = Depends(require_roles(*ALL_ROLES)), db: Session = Depends(get_db)):
    po = _get(db, pid)
    if po.status != "draft":
        raise HTTPException(409, "Only draft orders can be edited")
    po.items.clear(); db.flush()
    from backend.models import PurchaseOrderItem
    for it in data.items:
        po.items.append(PurchaseOrderItem(medicine_id=it.medicine_id, quantity=it.quantity, unit_price=it.unit_price))
    po.supplier_id, po.expected_date, po.notes = data.supplier_id, data.expected_date, data.notes
    po.total_cost = round(sum(i.quantity * i.unit_price for i in po.items), 2)
    db.commit()
    return po_dict(po)


def _tx(pid, new, user, request, db):
    po = _get(db, pid)
    purchasing.transition(db, user, po, new, ip(request))
    db.commit()
    return po_dict(po)


@router.post("/{pid}/submit")
def submit(pid: int, request: Request, user: User = Depends(require_roles(*ALL_ROLES)), db: Session = Depends(get_db)):
    return _tx(pid, "pending_approval", user, request, db)


@router.post("/{pid}/approve")
def approve(pid: int, request: Request, user: User = approvers, db: Session = Depends(get_db)):
    return _tx(pid, "ordered", user, request, db)


@router.post("/{pid}/cancel")
def cancel(pid: int, request: Request, user: User = approvers, db: Session = Depends(get_db)):
    return _tx(pid, "cancelled", user, request, db)


@router.post("/{pid}/receive")
def receive(pid: int, data: ReceiveIn, request: Request, user: User = Depends(require_roles(*ALL_ROLES)), db: Session = Depends(get_db)):
    po = _get(db, pid)
    pur = purchasing.receive(db, user, po, data, ip=ip(request))
    return {"purchase_id": pur.id, "total_cost": pur.total_cost, "po": po_dict(po)}
