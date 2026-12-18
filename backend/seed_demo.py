"""Clearly-labelled DEMO data generator (flagged in settings -> pharmacy.demo_data = true).
Run:  python -m backend.seed_demo          (refuses to run if medicines already exist; use --force to add anyway)
Creates 3 demo users (password from DEMO_PASSWORD or random, printed once), suppliers, medicines, ~6 months of
purchases and sales produced through the same ledger rules as the live app, so analytics are internally consistent."""
import datetime as dt
import os
import random
import secrets
import sys

import numpy as np
from sqlalchemy import select

from backend.auth import hash_password
from backend.database import SessionLocal
from backend.main import bootstrap, init_db
from backend.models import (Batch, Medicine, MedicineCategory, Purchase, PurchaseItem, PurchaseOrder, PurchaseOrderItem, Role, Sale, SaleItem, StockMovement,
                            Supplier, SupplierMedicine, User)
from backend.services.inventory import sync_branch_inventory
from backend.services.settings import get_setting, set_setting
from backend.analytics import scoring
from backend.services.rules_engine import run_rules

DAYS = 180
MEDS = [  # name, generic, category, form, strength, cost, price, base daily demand
    ("Paracetamol 500", "Paracetamol", "Analgesic", "Tablet", "500 mg", 1.2, 2.0, 40), ("Ibuprofen 400", "Ibuprofen", "Analgesic", "Tablet", "400 mg", 1.8, 3.0, 18),
    ("Diclofenac 50", "Diclofenac", "Analgesic", "Tablet", "50 mg", 1.5, 2.6, 12), ("Amoxicillin 500", "Amoxicillin", "Antibiotic", "Capsule", "500 mg", 6.0, 9.5, 14),
    ("Azithromycin 500", "Azithromycin", "Antibiotic", "Tablet", "500 mg", 18.0, 27.0, 6), ("Ciprofloxacin 500", "Ciprofloxacin", "Antibiotic", "Tablet", "500 mg", 7.0, 11.0, 7),
    ("Cetirizine 10", "Cetirizine", "Antihistamine", "Tablet", "10 mg", 0.9, 1.8, 22), ("Loratadine 10", "Loratadine", "Antihistamine", "Tablet", "10 mg", 2.0, 3.5, 8),
    ("Omeprazole 20", "Omeprazole", "Gastro", "Capsule", "20 mg", 2.2, 4.0, 20), ("Pantoprazole 40", "Pantoprazole", "Gastro", "Tablet", "40 mg", 3.0, 5.5, 16),
    ("ORS Sachet", "Oral rehydration salts", "Gastro", "Powder", "21 g", 8.0, 14.0, 9), ("Metformin 500", "Metformin", "Antidiabetic", "Tablet", "500 mg", 1.4, 2.4, 26),
    ("Glimepiride 2", "Glimepiride", "Antidiabetic", "Tablet", "2 mg", 3.5, 6.0, 10), ("Amlodipine 5", "Amlodipine", "Cardiac", "Tablet", "5 mg", 1.6, 3.0, 18),
    ("Atorvastatin 10", "Atorvastatin", "Cardiac", "Tablet", "10 mg", 4.0, 7.5, 15), ("Losartan 50", "Losartan", "Cardiac", "Tablet", "50 mg", 3.2, 5.8, 12),
    ("Vitamin C 500", "Ascorbic acid", "Vitamins", "Tablet", "500 mg", 1.0, 2.2, 14), ("Vitamin D3 60K", "Cholecalciferol", "Vitamins", "Capsule", "60000 IU", 12.0, 20.0, 5),
    ("Cough Syrup 100ml", "Dextromethorphan", "Respiratory", "Syrup", "100 ml", 45.0, 72.0, 4), ("Salbutamol Inhaler", "Salbutamol", "Respiratory", "Inhaler", "100 mcg", 95.0, 140.0, 2),
    ("Betadine Ointment", "Povidone iodine", "Topical", "Ointment", "5%", 38.0, 60.0, 3), ("Hand Sanitizer 100ml", "Ethanol", "Topical", "Liquid", "100 ml", 30.0, 55.0, 3),
    ("Insulin Glargine", "Insulin glargine", "Antidiabetic", "Injection", "100 IU/ml", 420.0, 560.0, 1), ("Dolo 650", "Paracetamol", "Analgesic", "Tablet", "650 mg", 1.9, 3.2, 30),
    ("Rabeprazole 20", "Rabeprazole", "Gastro", "Tablet", "20 mg", 3.4, 6.2, 9),
]
SUPPLIERS = [("MediSupply Distributors", "Rakesh Nair", 0.92, "Net 30"), ("HealthFirst Pharma", "Anita Rao", 0.75, "Net 15"), ("Apex Wholesale Drugs", "Imran Sheikh", 0.55, "Net 45"),
             ("CityMed Traders", "Priya Menon", 0.85, "Net 30")]


def run(force=False):
    init_db(); bootstrap()
    rng = np.random.default_rng(42); random.seed(42)
    with SessionLocal() as db:
        if db.scalar(select(Medicine)) and not force:
            print("Medicines already exist – refusing to seed (use --force)."); return
        today = dt.date.today(); start = today - dt.timedelta(days=DAYS)
        pw = os.getenv("DEMO_PASSWORD") or secrets.token_urlsafe(9) + "7x"
        roles = {r.name: r.id for r in db.scalars(select(Role))}
        users = {}
        for uname, full, role in (("pharmacist", "Demo Pharmacist", "pharmacist"), ("staff", "Demo Inventory Staff", "inventory_staff")):
            if not db.scalar(select(User).where(User.username == uname)):
                u = User(username=uname, full_name=full, email=f"{uname}@demo.local", password_hash=hash_password(pw), role_id=roles[role]); db.add(u); db.flush(); users[uname] = u
        admin = db.scalar(select(User).where(User.role_id == roles["admin"])); pharm = users.get("pharmacist") or admin
        cats = {}
        for c in sorted({m[2] for m in MEDS}):
            cats[c] = MedicineCategory(name=c); db.add(cats[c])
        sups = []
        for name, contact, quality, terms in SUPPLIERS:
            s = Supplier(name=name, contact_person=contact, phone="9876500000", email=f"sales@{name.split()[0].lower()}.demo", payment_terms=terms,
                         categories="General", rating=round(2.5 + quality * 2.5, 1) if quality < 0.99 else 5); db.add(s); sups.append((s, quality))
        db.flush()
        meds = []
        for i, (n, g, c, f, st, cost, price, base) in enumerate(MEDS):
            m = Medicine(name=n, generic_name=g, category_id=cats[c].id, dosage_form=f, strength=st, manufacturer="Demo Pharma Ltd", barcode=f"8901{i:08d}",
                         min_stock=int(base * 5), reorder_level=int(base * 9), description="DEMO DATA"); db.add(m); meds.append(m)
        db.flush()
        for m, (n, g, c, f, st, cost, price, base) in zip(meds, MEDS):
            for s, q in random.sample(sups, 3):
                db.add(SupplierMedicine(supplier_id=s.id, medicine_id=m.id, unit_price=round(cost * random.uniform(0.95, 1.12), 2), lead_time_days=random.choice([3, 5, 7]) + (2 if q < 0.6 else 0)))
        db.flush()
        sm = {(x.supplier_id, x.medicine_id): x for x in db.scalars(select(SupplierMedicine))}
        # ---- purchases: a receipt roughly every 28 days per medicine (supplier punctuality varies) ----
        batches = {m.id: [] for m in meds}
        wd = lambda d: d  # noqa: E731
        for m, (n, g, c, f, st, cost, price, base) in zip(meds, MEDS):
            d = start - dt.timedelta(days=random.randint(0, 10)); k = 0
            while d <= today:
                s, q = random.choice([x for x in sups if (x[0].id, m.id) in sm]); lead = sm[(s.id, m.id)].lead_time_days
                order_date = d; expected = order_date + dt.timedelta(days=lead)
                late = 0 if random.random() < q else random.randint(2, 9); received = expected + dt.timedelta(days=late)
                if received > today: break
                growth = 1 + 0.003 * (DAYS - (today - received).days)
                qty = max(10, int(base * 31 * growth * random.uniform(1.0, 1.25) * (0.25 if (m.id % 9 == 0 and received > today - dt.timedelta(days=40)) else 1)))
                unit = sm[(s.id, m.id)].unit_price
                po = PurchaseOrder(po_number=f"PO-D{m.id:03d}{k:02d}", supplier_id=s.id, status="received", order_date=order_date, expected_date=expected, total_cost=round(qty * unit, 2),
                                   created_by=admin.id, approved_by=admin.id, source="manual")
                poi = PurchaseOrderItem(medicine_id=m.id, quantity=qty, received_qty=qty, unit_price=unit); po.items.append(poi); db.add(po); db.flush()
                pur = Purchase(po_id=po.id, supplier_id=s.id, invoice_number=f"INV-{s.id}-{m.id}-{k}" if random.random() < q + 0.1 else "", received_date=received, expected_date=expected,
                               total_cost=round(qty * unit, 2), documentation_complete=random.random() < q + 0.05, received_by=admin.id); db.add(pur); db.flush()
                shelf = random.choice([240, 300, 420, 540]) if received < today - dt.timedelta(days=100) else random.choice([75, 200, 365, 540, 540])
                b = Batch(medicine_id=m.id, supplier_id=s.id, batch_number=f"B{m.id:03d}{k:02d}", mfg_date=received - dt.timedelta(days=40), expiry_date=received + dt.timedelta(days=shelf),
                          purchase_price=unit, selling_price=price, initial_qty=qty, available_qty=qty, received_date=received); db.add(b); db.flush()
                rej = random.choice([0, 0, 0, int(qty * 0.03)]) if q < 0.8 else 0
                pur.items.append(PurchaseItem(po_item_id=poi.id, medicine_id=m.id, batch_id=b.id, batch_number=b.batch_number, quantity=qty, rejected_qty=rej, unit_price=unit, mfg_date=b.mfg_date, expiry_date=b.expiry_date))
                db.add(StockMovement(medicine_id=m.id, batch_id=b.id, movement_type="purchase", quantity=qty, reason="Demo receipt", reference_type="purchase", reference_id=pur.id, user_id=admin.id,
                                     created_at=dt.datetime.combine(received, dt.time(9, 30))))
                batches[m.id].append(b); k += 1; d += dt.timedelta(days=random.randint(24, 32))
        db.flush()
        # ---- sales: daily Poisson demand with weekday pattern, FEFO over batches received & not expired on that day ----
        dow = [1.0, 0.95, 0.95, 1.0, 1.1, 1.25, 0.8]; inv = 0
        for off in range(DAYS, -1, -1):
            day = today - dt.timedelta(days=off)
            for m, (n, g, c, f, st, cost, price, base) in zip(meds, MEDS):
                if m.id % 11 == 0 and off < 25: continue  # one slow item with no recent sale
                want = int(rng.poisson(base * dow[day.weekday()] * (1 + 0.003 * (DAYS - off))))
                if want <= 0: continue
                avail = sorted([b for b in batches[m.id] if b.received_date <= day and b.expiry_date >= day and b.available_qty > 0], key=lambda b: (b.expiry_date, b.id))
                if not avail: continue
                sale = None; left = want
                for b in avail:
                    take = min(left, b.available_qty)
                    if take <= 0: continue
                    if sale is None:
                        inv += 1; disc = random.choice([0, 0, 0, 5])
                        sale = Sale(invoice_number=f"INV-D{day:%y%m%d}-{inv:05d}", sold_by=pharm.id, sale_date=dt.datetime.combine(day, dt.time(random.randint(9, 20), random.randint(0, 59))), customer_name="",
                                    discount_percent=disc, payment_method=random.choice(["cash", "upi", "card"])); db.add(sale); db.flush()
                    b.available_qty -= take; left -= take
                    db.add(SaleItem(sale_id=sale.id, medicine_id=m.id, batch_id=b.id, quantity=take, unit_price=b.selling_price, unit_cost=b.purchase_price))
                    db.add(StockMovement(medicine_id=m.id, batch_id=b.id, movement_type="sale", quantity=-take, reference_type="sale", reference_id=sale.id, user_id=pharm.id, reason=sale.invoice_number, created_at=sale.sale_date))
                    sale.subtotal = round(sale.subtotal + take * b.selling_price, 2)
                    if left == 0: break
                if sale:
                    sale.discount_amount = round(sale.subtotal * sale.discount_percent / 100, 2); sale.total = round(sale.subtotal - sale.discount_amount, 2)
            if off % 20 == 0: db.flush()
        db.flush()
        # ---- demo situations: expired batch left on shelf, recalled batch, pending PO, small adjustments ----
        m0 = meds[17]; exp = Batch(medicine_id=m0.id, supplier_id=sups[0][0].id, batch_number="B-OLD-01", expiry_date=today - dt.timedelta(days=12), mfg_date=today - dt.timedelta(days=700),
                                   purchase_price=12.0, selling_price=20.0, initial_qty=60, available_qty=35, received_date=today - dt.timedelta(days=420)); db.add(exp); db.flush()
        db.add(StockMovement(medicine_id=m0.id, batch_id=exp.id, movement_type="purchase", quantity=35, reason="Demo opening stock", created_at=dt.datetime.combine(today - dt.timedelta(days=420), dt.time(10, 0))))
        m1 = meds[4]; po = PurchaseOrder(po_number="PO-DEMO-OPEN", supplier_id=sups[0][0].id, status="ordered", order_date=today - dt.timedelta(days=9), expected_date=today - dt.timedelta(days=2), total_cost=5400, created_by=admin.id, approved_by=admin.id)
        po.items.append(PurchaseOrderItem(medicine_id=m1.id, quantity=300, unit_price=18.0)); db.add(po)
        for b in batches[meds[13].id][-1:]:
            if b.available_qty > 5:
                b.available_qty -= 3; db.add(StockMovement(medicine_id=b.medicine_id, batch_id=b.id, movement_type="adjustment", quantity=-3, reason="Demo cycle-count correction", created_at=dt.datetime.now() - dt.timedelta(days=10)))
        db.flush()
        for m in meds: sync_branch_inventory(db, m.id, 1)
        set_setting(db, "pharmacy", {"demo_data": True, "name": "PharmaTrack Demo Pharmacy"})
        db.commit()
        scoring.backfill_history(db, 5); db.commit()
        print("Alerts:", run_rules(db))
        print(f"Demo seeded: {len(meds)} medicines, {db.scalar(select(__import__('sqlalchemy').func.count()).select_from(Sale))} sales.")
        if users: print(f"Demo logins -> pharmacist / staff   password: {pw}")


if __name__ == "__main__":
    run(force="--force" in sys.argv)
