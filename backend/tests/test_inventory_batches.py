import datetime as dt

from backend.services.inventory import classify_expiry
from backend.tests.conftest import D, mk_batch, mk_med, mk_supplier

TH = {"critical_days": 30, "warning_days": 60, "upcoming_days": 90}


def test_medicine_create_and_duplicate_validation(client, pharm):
    m = mk_med(client, pharm)
    assert m["code"].startswith("MED-")
    dup = client.post("/api/medicines", headers=pharm, json={"name": "paracetamol", "strength": "500 MG", "dosage_form": "tablet", "manufacturer": "ACME"})
    assert dup.status_code == 409
    assert client.post("/api/medicines", headers=pharm, json={"name": "Paracetamol", "strength": "650 mg", "dosage_form": "Tablet", "manufacturer": "Acme"}).status_code == 201
    assert client.post("/api/medicines", headers=pharm, json={"name": "", "min_stock": -1}).status_code == 422


def test_expiry_classification_boundaries():
    t = D()
    f = lambda n: classify_expiry(t + dt.timedelta(days=n), t, TH)  # noqa: E731
    assert f(-1) == "expired" and f(0) == "critical" and f(30) == "critical" and f(31) == "warning"
    assert f(60) == "warning" and f(61) == "upcoming" and f(90) == "upcoming" and f(91) == "safe"


def test_configurable_thresholds(client, admin, pharm):
    m = mk_med(client, pharm)
    mk_batch(client, pharm, m["id"], days=45)
    assert client.get("/api/batches", headers=pharm).json()[0]["expiry_class"] == "warning"
    client.put("/api/settings/rules", headers=admin, json={"value": {"expiry_rules": {"critical_days": 50, "warning_days": 70, "upcoming_days": 100}}})
    assert client.get("/api/batches", headers=pharm).json()[0]["expiry_class"] == "critical"
    assert client.put("/api/settings/rules", headers=admin, json={"value": {"expiry_rules": {"critical_days": 90, "warning_days": 60}}}).status_code == 422


def test_batch_creation_rules(client, pharm):
    m = mk_med(client, pharm)
    mk_batch(client, pharm, m["id"])
    r = client.post("/api/batches", headers=pharm, json={"medicine_id": m["id"], "batch_number": "B1", "expiry_date": (D() + dt.timedelta(days=100)).isoformat(), "purchase_price": 1, "selling_price": 2, "quantity": 5})
    assert r.status_code == 409
    r = client.post("/api/batches", headers=pharm, json={"medicine_id": m["id"], "batch_number": "OLD", "expiry_date": (D() - dt.timedelta(days=1)).isoformat(), "purchase_price": 1, "selling_price": 2, "quantity": 5})
    assert r.status_code == 422
    r = client.post("/api/batches", headers=pharm, json={"medicine_id": m["id"], "batch_number": "NEG", "expiry_date": (D() + dt.timedelta(days=100)).isoformat(), "purchase_price": 1, "selling_price": 2, "quantity": 0})
    assert r.status_code == 422


def test_stock_adjustment_audited_and_never_negative(client, pharm):
    m = mk_med(client, pharm)
    b = mk_batch(client, pharm, m["id"], qty=10)
    assert client.post(f"/api/batches/{b['id']}/adjust", headers=pharm, json={"delta": -3, "reason": "damaged"}).json()["available_qty"] == 7
    assert client.post(f"/api/batches/{b['id']}/adjust", headers=pharm, json={"delta": -8, "reason": "too many"}).status_code == 422
    assert client.post(f"/api/batches/{b['id']}/adjust", headers=pharm, json={"delta": -1, "reason": ""}).status_code == 422
    hist = client.get(f"/api/batches/{b['id']}", headers=pharm).json()["history"]
    assert [h["quantity"] for h in hist] == [-3, 10]


def test_stock_calculations_and_archive_rules(client, pharm):
    m = mk_med(client, pharm)
    mk_batch(client, pharm, m["id"], "B1", qty=40)
    mk_batch(client, pharm, m["id"], "B2", qty=60, days=400)
    row = client.get("/api/medicines", headers=pharm).json()[0]
    assert row["total_stock"] == 100 and row["sellable_stock"] == 100 and row["stock_status"] == "ok"
    assert client.delete(f"/api/medicines/{m['id']}", headers=pharm).status_code == 409   # has stock


def test_low_and_out_of_stock_alerts(client, pharm, db):
    from backend.services.rules_engine import run_rules
    a = mk_med(client, pharm, "LowDrug", min_stock=50)
    b = mk_med(client, pharm, "GoneDrug", min_stock=5)
    mk_batch(client, pharm, a["id"], qty=20)
    mk_batch(client, pharm, b["id"], qty=5)
    client.post(f"/api/batches/{client.get('/api/batches?medicine_id=' + str(b['id']), headers=pharm).json()[0]['id']}/adjust", headers=pharm, json={"delta": -5, "reason": "count"})
    res = run_rules(db)
    types = {(x["type"], x["medicine_id"]) for x in client.get("/api/alerts", headers=pharm).json()}
    assert ("low_stock", a["id"]) in types and ("out_of_stock", b["id"]) in types
    assert res["created"] > 0


def test_alert_deduplication_and_auto_resolve(client, pharm, db):
    from backend.services.rules_engine import run_rules
    m = mk_med(client, pharm, min_stock=50)
    b = mk_batch(client, pharm, m["id"], qty=20, days=10)
    run_rules(db)
    n1 = len(client.get("/api/alerts", headers=pharm).json())
    assert run_rules(db)["created"] == 0                       # no duplicates
    assert len(client.get("/api/alerts", headers=pharm).json()) == n1
    assert any(a["type"] == "critical_expiry" for a in client.get("/api/alerts", headers=pharm).json())
    client.post(f"/api/batches/{b['id']}/adjust", headers=pharm, json={"delta": 500, "reason": "restock"})
    assert run_rules(db)["auto_resolved"] >= 1                  # low-stock condition cleared
    hist = client.get("/api/alerts?history=true&status=resolved", headers=pharm).json()
    assert hist and hist[0]["resolution_note"].startswith("Auto-resolved")


def test_alert_read_and_resolve(client, pharm, db):
    from backend.services.rules_engine import run_rules
    m = mk_med(client, pharm)
    mk_batch(client, pharm, m["id"], days=5)
    run_rules(db)
    a = client.get("/api/alerts", headers=pharm).json()[0]
    assert client.post(f"/api/alerts/{a['id']}/read", headers=pharm).json()["status"] == "read"
    assert client.post(f"/api/alerts/{a['id']}/resolve", headers=pharm).json()["status"] == "resolved"
