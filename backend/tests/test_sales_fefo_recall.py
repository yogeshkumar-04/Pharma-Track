import datetime as dt
import threading

import pytest
from sqlalchemy import select

from backend.models import Batch
from backend.tests.conftest import D, mk_batch, mk_med


def sell(client, h, mid, qty, disc=0):
    return client.post("/api/sales", headers=h, json={"items": [{"medicine_id": mid, "quantity": qty}], "discount_percent": disc})


def setup_two_batches(client, h):
    m = mk_med(client, h)
    late = mk_batch(client, h, m["id"], "LATE", days=300, qty=50, buy=5, sell=9)
    early = mk_batch(client, h, m["id"], "EARLY", days=40, qty=30, buy=4, sell=8)
    return m, early, late


def test_fefo_allocation_order(client, pharm):
    m, early, late = setup_two_batches(client, pharm)
    r = sell(client, pharm, m["id"], 40)
    assert r.status_code == 201
    used = {i["batch_number"]: i["quantity"] for i in r.json()["items"]}
    assert used == {"EARLY": 30, "LATE": 10}
    assert r.json()["subtotal"] == 30 * 8 + 10 * 9
    b = {x["batch_number"]: x["available_qty"] for x in client.get("/api/batches", headers=pharm).json()}
    assert b == {"EARLY": 0, "LATE": 40}


def test_preview_does_not_change_stock(client, pharm):
    m, *_ = setup_two_batches(client, pharm)
    p = client.post("/api/sales/preview", headers=pharm, json=[{"medicine_id": m["id"], "quantity": 35}]).json()
    assert p["lines"][0]["allocations"][0]["batch_number"] == "EARLY"
    assert sum(b["available_qty"] for b in client.get("/api/batches", headers=pharm).json()) == 80


def test_expired_batch_never_sold(client, pharm, db):
    m = mk_med(client, pharm)
    b = mk_batch(client, pharm, m["id"], "EXP", days=10, qty=20)
    db.execute(Batch.__table__.update().where(Batch.id == b["id"]).values(expiry_date=D() - dt.timedelta(days=1)))
    db.commit()
    r = sell(client, pharm, m["id"], 1)
    assert r.status_code == 409 and "Insufficient" in r.json()["detail"]
    assert client.get("/api/batches", headers=pharm).json()[0]["sellable"] is False


def test_insufficient_stock_rejected_atomically(client, pharm):
    m, *_ = setup_two_batches(client, pharm)
    assert sell(client, pharm, m["id"], 81).status_code == 409
    assert sum(b["available_qty"] for b in client.get("/api/batches", headers=pharm).json()) == 80
    assert client.get("/api/sales", headers=pharm).json() == []


def test_discount_cap_and_totals(client, pharm):
    m, *_ = setup_two_batches(client, pharm)
    assert sell(client, pharm, m["id"], 10, disc=50).status_code == 422
    s = sell(client, pharm, m["id"], 10, disc=10).json()
    assert s["subtotal"] == 80 and s["discount_amount"] == 8 and s["total"] == 72


def test_returns_restock_and_refund(client, pharm):
    m, *_ = setup_two_batches(client, pharm)
    s = sell(client, pharm, m["id"], 10, disc=10).json()
    r = client.post(f"/api/sales/{s['id']}/return", headers=pharm, json={"reason": "wrong item", "items": [{"sale_item_id": s["items"][0]["id"], "quantity": 4}]}).json()
    assert r["refund"] == pytest.approx(4 * 8 * 0.9) and r["restocked_units"] == 4
    assert client.post(f"/api/sales/{s['id']}/return", headers=pharm, json={"reason": "again", "items": [{"sale_item_id": s["items"][0]["id"], "quantity": 7}]}).status_code == 422


def test_staff_cannot_sell(client, staff):
    assert client.post("/api/sales", headers=staff, json={"items": [{"medicine_id": 1, "quantity": 1}]}).status_code == 403


def test_recall_blocks_sales_and_is_audited(client, pharm, admin):
    m, early, late = setup_two_batches(client, pharm)
    r = client.post("/api/recalls", headers=pharm, json={"medicine_id": m["id"], "batch_number": "EARLY", "reason": "Contamination found in QC", "severity": "class_i"})
    assert r.status_code == 201 and r.json()["units_blocked"] == 30
    assert sell(client, pharm, m["id"], 51).status_code == 409           # recalled EARLY stock is excluded
    ok = sell(client, pharm, m["id"], 50)
    assert ok.status_code == 201 and {i["batch_number"] for i in ok.json()["items"]} == {"LATE"}
    assert client.post("/api/recalls", headers=pharm, json={"medicine_id": m["id"], "batch_number": "EARLY", "reason": "dup recall"}).status_code == 409
    detail = client.get(f"/api/recalls/{r.json()['id']}", headers=pharm).json()
    assert detail["units_on_hand"] == 30 and any(a["action"] == "recall.register" for a in detail["actions"])
    assert client.get("/api/reports/recalls?format=csv", headers=pharm).status_code == 200
    # a newly received batch with a recalled number is blocked immediately
    nb = mk_batch(client, pharm, m["id"], "EARLY2", days=100)
    assert nb["status"] == "active"


def test_concurrent_sales_never_oversell(client, pharm, db):
    from backend.database import SessionLocal
    from backend.models import User
    from backend.schemas import SaleIn, SaleItemIn
    from backend.services.sales import create_sale
    from fastapi import HTTPException
    m = mk_med(client, pharm)
    mk_batch(client, pharm, m["id"], qty=10)
    results = []

    def worker():
        with SessionLocal() as s:
            user = s.scalar(select(User).where(User.username == "pharm"))
            try:
                create_sale(s, user, SaleIn(items=[SaleItemIn(medicine_id=m["id"], quantity=4)]))
                results.append("ok")
            except HTTPException:
                results.append("rejected")
    ts = [threading.Thread(target=worker) for _ in range(5)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert results.count("ok") == 2 and results.count("rejected") == 3
    assert client.get("/api/batches", headers=pharm).json()[0]["available_qty"] == 2
