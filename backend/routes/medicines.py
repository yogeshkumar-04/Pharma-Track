import csv
import io

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.auth import ADMIN, ALL_ROLES, CLINICAL, PHARMACIST, STAFF, require_roles
from backend.database import get_db
from backend.models import Batch, Medicine, MedicineCategory, User
from backend.schemas import CategoryIn, MedicineIn
from backend.services import audit
from backend.services.inventory import stock_summary
from backend.utils.gs1 import parse_gs1
from backend.utils.serializers import batch_dict, medicine_dict
from backend.services.inventory import active_recall_keys
from backend.services.settings import expiry_thresholds

router = APIRouter(prefix="/api", tags=["Medicines"])
anyone = Depends(require_roles(*ALL_ROLES))
writers = Depends(require_roles(ADMIN, PHARMACIST, STAFF))
CSV_COLS = ["name", "generic_name", "brand_name", "category", "manufacturer", "dosage_form", "strength", "unit", "barcode", "description", "min_stock", "reorder_level"]


def _dup(db, d: MedicineIn, exclude_id=None):
    q = select(Medicine).where(func.lower(Medicine.name) == d.name.lower(), func.lower(Medicine.strength) == d.strength.lower(),
                               func.lower(Medicine.dosage_form) == d.dosage_form.lower(), func.lower(Medicine.manufacturer) == d.manufacturer.lower())
    if exclude_id:
        q = q.where(Medicine.id != exclude_id)
    if db.scalar(q):
        raise HTTPException(409, "A medicine with the same name, strength, dosage form and manufacturer already exists")
    if d.barcode:
        bq = select(Medicine).where(Medicine.barcode == d.barcode)
        if exclude_id:
            bq = bq.where(Medicine.id != exclude_id)
        if db.scalar(bq):
            raise HTTPException(409, "This barcode is already assigned to another medicine")


@router.get("/categories", dependencies=[anyone])
def categories(db: Session = Depends(get_db)):
    return [{"id": c.id, "name": c.name} for c in db.scalars(select(MedicineCategory).order_by(MedicineCategory.name))]


@router.post("/categories", status_code=201)
def add_category(data: CategoryIn, user: User = writers, db: Session = Depends(get_db)):
    if db.scalar(select(MedicineCategory).where(func.lower(MedicineCategory.name) == data.name.lower())):
        raise HTTPException(409, "Category already exists")
    c = MedicineCategory(name=data.name.strip())
    db.add(c); db.flush()
    audit.log(db, user, "category.create", "category", c.id, {"name": c.name})
    db.commit()
    return {"id": c.id, "name": c.name}


@router.get("/medicines", dependencies=[anyone])
def list_medicines(search: str = "", category_id: int | None = None, status: str | None = None, archived: bool = False,
                   sort: str = "name", order: str = "asc", db: Session = Depends(get_db)):
    q = select(Medicine).where(Medicine.is_archived == archived)
    if search:
        like = f"%{search.strip().lower()}%"
        q = q.where(func.lower(Medicine.name).like(like) | func.lower(Medicine.generic_name).like(like) | func.lower(Medicine.brand_name).like(like) | (Medicine.barcode == search.strip()))
    if category_id:
        q = q.where(Medicine.category_id == category_id)
    stock = stock_summary(db)
    rows = [medicine_dict(m, stock) for m in db.scalars(q)]
    if status:
        rows = [r for r in rows if r["stock_status"] == status]
    key = sort if rows and sort in rows[0] else "name"
    rows.sort(key=lambda r: (r[key] is None, str(r[key]).lower() if isinstance(r[key], str) else r[key]), reverse=(order == "desc"))
    return rows


@router.post("/medicines", status_code=201)
def create_medicine(data: MedicineIn, request: Request, user: User = writers, db: Session = Depends(get_db)):
    _dup(db, data)
    if data.category_id and not db.get(MedicineCategory, data.category_id):
        raise HTTPException(404, "Category not found")
    m = Medicine(**data.model_dump())
    db.add(m)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Duplicate medicine")
    audit.log(db, user, "medicine.create", "medicine", m.id, {"name": m.name}, request.client.host if request.client else "")
    db.commit()
    return medicine_dict(m, stock_summary(db))


@router.get("/medicines/export", dependencies=[anyone])
def export_medicines(db: Session = Depends(get_db)):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_COLS + ["total_stock", "sellable_stock"])
    stock = stock_summary(db)
    for m in db.scalars(select(Medicine).where(Medicine.is_archived == False).order_by(Medicine.name)):  # noqa: E712
        d = medicine_dict(m, stock)
        w.writerow([d["category"] if c == "category" else d[c] for c in CSV_COLS] + [d["total_stock"], d["sellable_stock"]])
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=medicines.csv"})


@router.post("/medicines/import")
async def import_medicines(file: UploadFile = File(...), user: User = writers, db: Session = Depends(get_db)):
    raw = await file.read()
    if len(raw) > 2_000_000:
        raise HTTPException(413, "File too large (max 2 MB)")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "CSV must be UTF-8 encoded")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or "name" not in [f.strip().lower() for f in reader.fieldnames]:
        raise HTTPException(422, "CSV must have a header row including a 'name' column")
    created, skipped, errors = 0, 0, []
    cats = {c.name.lower(): c for c in db.scalars(select(MedicineCategory))}
    for i, row in enumerate(reader, start=2):
        row = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
        sp = db.begin_nested()  # savepoint: a bad row must not discard rows already imported
        try:
            cat = None
            if row.get("category"):
                cat = cats.get(row["category"].lower())
                if not cat:
                    cat = MedicineCategory(name=row["category"])
                    db.add(cat); db.flush()
                    cats[cat.name.lower()] = cat
            data = MedicineIn(**{k: row[k] for k in CSV_COLS if k not in ("category", "min_stock", "reorder_level") and row.get(k)},
                              category_id=cat.id if cat else None, min_stock=int(row.get("min_stock") or 0), reorder_level=int(row.get("reorder_level") or 0))
            try:
                _dup(db, data)
            except HTTPException:
                sp.commit()
                skipped += 1
                continue
            db.add(Medicine(**data.model_dump()))
            db.flush()
            sp.commit()
            created += 1
        except Exception as e:  # noqa: BLE001 – report row-level problems to the user
            sp.rollback()
            errors.append({"line": i, "error": str(e)[:160]})
    audit.log(db, user, "medicine.import", "medicine", None, {"created": created, "skipped_duplicates": skipped, "errors": len(errors)})
    db.commit()
    return {"created": created, "skipped_duplicates": skipped, "errors": errors[:50]}


@router.get("/medicines/{mid}", dependencies=[anyone])
def get_medicine(mid: int, db: Session = Depends(get_db)):
    m = db.get(Medicine, mid)
    if not m:
        raise HTTPException(404, "Medicine not found")
    th, rec = expiry_thresholds(db), active_recall_keys(db)
    batches = db.scalars(select(Batch).where(Batch.medicine_id == mid).order_by(Batch.expiry_date))
    return {**medicine_dict(m, stock_summary(db)), "batches": [batch_dict(b, th, recalled_keys=rec) for b in batches]}


@router.put("/medicines/{mid}")
def update_medicine(mid: int, data: MedicineIn, request: Request, user: User = writers, db: Session = Depends(get_db)):
    m = db.get(Medicine, mid)
    if not m:
        raise HTTPException(404, "Medicine not found")
    _dup(db, data, exclude_id=mid)
    for k, v in data.model_dump().items():
        setattr(m, k, v)
    audit.log(db, user, "medicine.update", "medicine", m.id, {"name": m.name}, request.client.host if request.client else "")
    db.commit()
    return medicine_dict(m, stock_summary(db))


@router.delete("/medicines/{mid}")
def archive_medicine(mid: int, restore: bool = False, user: User = Depends(require_roles(ADMIN, PHARMACIST)), db: Session = Depends(get_db)):
    """Medicines are archived, never hard-deleted, so batch/sales history stays intact."""
    m = db.get(Medicine, mid)
    if not m:
        raise HTTPException(404, "Medicine not found")
    if not restore and stock_summary(db).get(mid, {}).get("physical", 0) > 0:
        raise HTTPException(409, "Cannot archive a medicine that still has stock on hand – adjust or write off the stock first")
    m.is_archived = not restore
    audit.log(db, user, "medicine.restore" if restore else "medicine.archive", "medicine", m.id)
    db.commit()
    return {"id": m.id, "is_archived": m.is_archived}


@router.get("/barcode/{code}", dependencies=[anyone])
def barcode_lookup(code: str, db: Session = Depends(get_db)):
    """Resolve a scanned code. Supports plain barcodes and GS1 element strings (GTIN/batch/expiry).
    Parsed batch/expiry values are suggestions that must be confirmed manually."""
    code = code.strip()
    parsed = parse_gs1(code)
    candidates = [code]
    if parsed:
        g = parsed["gtin"]
        candidates += [g, g.lstrip("0")]
    med = None
    for c in candidates:
        med = db.scalar(select(Medicine).where(Medicine.barcode == c, Medicine.is_archived == False))  # noqa: E712
        if med:
            break
    if not med:
        return {"found": False, "parsed": parsed, "message": "No medicine with this barcode. Add it manually or assign the barcode to a medicine."}
    th, rec = expiry_thresholds(db), active_recall_keys(db)
    batches = db.scalars(select(Batch).where(Batch.medicine_id == med.id, Batch.available_qty > 0).order_by(Batch.expiry_date))
    return {"found": True, "medicine": medicine_dict(med, stock_summary(db)), "parsed": parsed,
            "batches": [batch_dict(b, th, recalled_keys=rec) for b in batches]}
