import datetime as dt

import pytest

from backend.tests.conftest import D, mk_batch, mk_med, mk_supplier


def mk_po(client, h, sup, med, qty=100, price=5.0, expected_days=5, approve=True):
    r = client.post("/api/purchase-orders", headers=h, json={"supplier_id": sup["id"], "expected_date": (D() + dt.timedelta(days=expected_days)).isoformat(),
                                                             "items": [{"medicine_id": med["id"], "quantity": qty, "unit_price": price}]})
    assert r.status_code == 201, r.text
    po = r.json()
    if approve:
        assert client.post(f"/api/purchase-orders/{po['id']}/submit", headers=h).status_code == 200
        po = client.post(f"/api/purchase-orders/{po['id']}/approve", headers=h).json()
    return po


def recv(client, h, po, qty, batch="PB1", days=365, rejected=0, received_date=None):
    body = {"invoice_number": "INV-1", "items": [{"po_item_id": po["items"][0]["id"], "quantity": qty, "rejected_quantity": rejected, "batch_number": batch,
                                                  "expiry_date": (D() + dt.timedelta(days=days)).isoformat(), "selling_price": 9.0}]}
    if received_date:
        body["received_date"] = received_date.isoformat()
    return client.post(f"/api/purchase-orders/{po['id']}/receive", headers=h, json=body)


def test_po_lifecycle_and_stock_only_on_receipt(client, pharm):
    sup, med = mk_supplier(client, pharm), mk_med(client, pharm)
    po = mk_po(client, pharm, sup, med, approve=False)
    assert po["status"] == "draft" and po["total_cost"] == 500
    assert client.post(f"/api/purchase-orders/{po['id']}/receive", headers=pharm, json={"items": []}).status_code == 422
    client.post(f"/api/purchase-orders/{po['id']}/submit", headers=pharm)
    assert client.get("/api/medicines", headers=pharm).json()[0]["total_stock"] == 0      # ordering does not add stock
    assert recv(client, pharm, po, 10).status_code == 409                                    # not approved yet
    client.post(f"/api/purchase-orders/{po['id']}/approve", headers=pharm)
    r1 = recv(client, pharm, po, 60)
    assert r1.status_code == 200 and r1.json()["po"]["status"] == "partially_received"
    assert client.get("/api/medicines", headers=pharm).json()[0]["total_stock"] == 60
    assert recv(client, pharm, po, 50, "PB2").status_code == 422                             # over-receipt
    assert recv(client, pharm, po, 40, "PB2").json()["po"]["status"] == "received"
    assert client.get("/api/medicines", headers=pharm).json()[0]["total_stock"] == 100
    assert client.post(f"/api/purchase-orders/{po['id']}/cancel", headers=pharm).status_code == 409


def test_cannot_receive_expired_and_staff_cannot_approve(client, pharm, staff):
    sup, med = mk_supplier(client, pharm), mk_med(client, pharm)
    po = mk_po(client, staff, sup, med, approve=False)
    client.post(f"/api/purchase-orders/{po['id']}/submit", headers=staff)
    assert client.post(f"/api/purchase-orders/{po['id']}/approve", headers=staff).status_code == 403
    client.post(f"/api/purchase-orders/{po['id']}/approve", headers=pharm)
    assert recv(client, pharm, po, 10, days=-3).status_code == 422


def test_supplier_scoring_is_transparent_and_data_driven(client, pharm, admin):
    good, bad = mk_supplier(client, pharm, "Good Co"), mk_supplier(client, pharm, "Bad Co")
    med = mk_med(client, pharm)
    empty = client.get("/api/suppliers/comparison", headers=pharm).json()
    assert all(s["score"] is None for s in empty["suppliers"])                                # no data -> no invented score
    p1 = mk_po(client, pharm, good, med, price=5.0, expected_days=3)
    recv(client, pharm, p1, 100, "G1")                                                       # on time, cheap
    p2 = mk_po(client, pharm, bad, med, price=8.0, expected_days=-4)
    recv(client, pharm, p2, 90, "BD1", rejected=10)                                          # late, dearer, rejects
    data = {s["supplier"]: s for s in client.get("/api/suppliers/comparison", headers=pharm).json()["suppliers"]}
    assert data["Good Co"]["components"]["punctuality"] == 100 and data["Bad Co"]["components"]["punctuality"] == 0
    assert data["Good Co"]["components"]["price"] == 100 and data["Bad Co"]["components"]["price"] == pytest.approx(62.5)
    assert data["Bad Co"]["components"]["accuracy"] == 90
    assert data["Good Co"]["score"] > data["Bad Co"]["score"]
    r = client.put("/api/settings/supplier_score_weights", headers=admin, json={"value": {"punctuality": 1, "price": 0, "accuracy": 0, "quality": 0, "reliability": 0}})
    assert r.status_code == 200
    data = {s["supplier"]: s for s in client.get("/api/suppliers/comparison", headers=pharm).json()["suppliers"]}
    assert data["Good Co"]["score"] == 100 and data["Bad Co"]["score"] == 0


def test_overdue_po_counts_against_supplier_and_alerts(client, pharm, db):
    from backend.services.rules_engine import run_rules
    sup, med = mk_supplier(client, pharm), mk_med(client, pharm)
    mk_po(client, pharm, sup, med, expected_days=-3)
    run_rules(db)
    assert any(a["type"] == "supplier_delay" for a in client.get("/api/alerts", headers=pharm).json())
    assert client.get(f"/api/suppliers/{sup['id']}", headers=pharm).json()["orders"][0]["overdue"] is True


def _sell_history(db, med_id, daily, days=30, price=8.0, cost=5.0):
    """Insert deterministic sales history (daily units for each of the last `days` days)."""
    from sqlalchemy import select
    from backend.models import Batch, Sale, SaleItem, User
    b = db.scalar(select(Batch).where(Batch.medicine_id == med_id))
    uid = db.scalar(select(User.id))
    for off in range(days - 1, -1, -1):
        s = Sale(invoice_number=f"H{med_id}-{off}", sold_by=uid, sale_date=dt.datetime.combine(D() - dt.timedelta(days=off), dt.time(12)), subtotal=daily * price, total=daily * price)
        s.items.append(SaleItem(medicine_id=med_id, batch_id=b.id, quantity=daily, unit_price=price, unit_cost=cost))
        db.add(s)
    db.commit()


def test_restock_reorder_formula_and_pending_orders(client, pharm, db):
    sup, med = mk_supplier(client, pharm), mk_med(client, pharm, min_stock=0, reorder_level=0)
    client.post(f"/api/suppliers/{sup['id']}/medicines", headers=pharm, json={"medicine_id": med["id"], "unit_price": 5.0, "lead_time_days": 5})
    mk_batch(client, pharm, med["id"], qty=1000)
    _sell_history(db, med["id"], 10)                                                         # demand = 10/day (constant, std 0)
    from backend.services.rules_engine import run_rules  # noqa: F401
    from backend.analytics.restock import compute_restock
    from sqlalchemy import update
    from backend.models import Batch
    db.execute(update(Batch).values(available_qty=40)); db.commit()                          # 40 on hand
    rec = compute_restock(db)[0]
    assert rec["avg_daily_demand"] == 10 and rec["lead_time_days"] == 5
    assert rec["reorder_point"] == 50                                                        # 10*5 + safety(0)
    assert rec["target_stock"] == 10 * (5 + 30)                                              # demand*(lead+cover)
    assert rec["recommended_qty"] == 350 - 40 and rec["supplier"] == "Sup A" and rec["estimated_cost"] == 310 * 5.0
    assert client.get("/api/restock", headers=pharm).json()[0]["recommended_qty"] == 310
    # existing pending order of 310 -> projected stock 350 > reorder point -> no new purchase
    po = mk_po(client, pharm, sup, med, qty=310)
    assert client.get("/api/restock", headers=pharm).json() == []
    # approve flow creates an ordered PO
    client.post(f"/api/purchase-orders/{po['id']}/cancel", headers=pharm)
    rec = client.get("/api/restock", headers=pharm).json()[0]
    r = client.post("/api/restock/approve", headers=pharm, json={"items": [{"medicine_id": rec["medicine_id"], "supplier_id": rec["supplier_id"], "quantity": rec["recommended_qty"]}]})
    assert r.status_code == 200 and r.json()["created"][0]["total_cost"] == 1550.0
    assert client.get("/api/restock", headers=pharm).json() == []


def test_restock_no_history_uses_reorder_level_only(client, pharm, db):
    med = mk_med(client, pharm, min_stock=5, reorder_level=30)
    from backend.analytics.restock import compute_restock
    rec = compute_restock(db)[0]
    assert rec["data_quality"] == "none" and rec["recommended_qty"] == 35
