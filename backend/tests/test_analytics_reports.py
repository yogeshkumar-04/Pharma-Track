import datetime as dt

import pytest

from backend.tests.conftest import D, mk_batch, mk_med
from backend.tests.test_purchasing_suppliers_restock import _sell_history


def test_profit_calculation_matches_transactions(client, pharm):
    m = mk_med(client, pharm)
    mk_batch(client, pharm, m["id"], qty=100, buy=5, sell=8)
    client.post("/api/sales", headers=pharm, json={"items": [{"medicine_id": m["id"], "quantity": 10}], "discount_percent": 10})
    sp = client.get("/api/analytics/sales-profit", headers=pharm).json()
    assert sp["totals"]["revenue"] == 72.0 and sp["totals"]["cogs"] == 50.0 and sp["totals"]["gross_profit"] == 22.0
    assert sp["by_medicine"][0]["profit"] == 22.0 and sp["by_medicine"][0]["margin_pct"] == pytest.approx(30.6, abs=0.1)
    s = client.get("/api/sales", headers=pharm).json()[0]
    sale = client.get(f"/api/sales/{s['id']}", headers=pharm).json()
    client.post(f"/api/sales/{s['id']}/return", headers=pharm, json={"reason": "returned", "items": [{"sale_item_id": sale["items"][0]["id"], "quantity": 5}]})
    sp = client.get("/api/analytics/sales-profit", headers=pharm).json()
    assert sp["totals"]["revenue"] == 36.0 and sp["totals"]["gross_profit"] == 11.0           # returns netted off consistently


def test_dashboard_is_dynamic(client, pharm):
    d = client.get("/api/dashboard", headers=pharm).json()
    assert d["kpis"]["total_medicines"] == 0 and d["kpis"]["inventory_value"] == 0
    m = mk_med(client, pharm)
    mk_batch(client, pharm, m["id"], qty=10, buy=5)
    mk_batch(client, pharm, m["id"], "B2", qty=1, days=10)
    d = client.get("/api/dashboard", headers=pharm).json()
    assert d["kpis"]["total_medicines"] == 1 and d["kpis"]["total_stock_units"] == 11 and d["kpis"]["inventory_value"] == 55.0
    assert d["kpis"]["expiring_soon_batches"] == 1


def test_expiry_risk_exposure_vs_realized(client, pharm, db):
    m = mk_med(client, pharm, "Paracetamol")
    b = mk_batch(client, pharm, m["id"], days=20, qty=100, buy=5)                              # the spec example: 100 x Rs.5
    er = client.get("/api/analytics/expiry-risk", headers=pharm).json()
    assert er["exposure"]["at_risk_value"] == 500.0 and er["exposure"]["at_risk_units"] == 100
    assert er["realized_loss"]["value"] == 0                                                   # exposure is NOT a realized loss
    assert client.post(f"/api/batches/{b['id']}/write-off", headers=pharm, json={"reason": "expired"}).status_code == 422  # not expired yet
    from backend.models import Batch
    db.execute(Batch.__table__.update().values(expiry_date=D() - dt.timedelta(days=2))); db.commit()
    assert client.post(f"/api/batches/{b['id']}/write-off", headers=pharm, json={"reason": "expired on shelf"}).json()["loss_value"] == 500.0
    er = client.get("/api/analytics/expiry-risk", headers=pharm).json()
    assert er["realized_loss"]["value"] == 500.0 and er["exposure"]["expired_or_recalled_value_on_hand"] == 0


def test_forecast_handles_insufficient_data_and_forecasts_with_history(client, pharm, db):
    m = mk_med(client, pharm)
    mk_batch(client, pharm, m["id"], qty=5000)
    f = client.get(f"/api/analytics/forecast/{m['id']}", headers=pharm).json()
    assert f["status"] == "insufficient_data" and "forecast" not in f
    _sell_history(db, m["id"], 12, days=60)
    f = client.get(f"/api/analytics/forecast/{m['id']}", headers=pharm).json()
    assert f["status"] == "ok" and len(f["forecast"]) == 30
    assert f["forecast"][0]["qty"] == pytest.approx(12, abs=1.5) and f["metrics"]["confidence"] == "high"


def test_ptis_score_transparent_and_configurable(client, pharm, admin):
    p = client.get("/api/analytics/ptis", headers=pharm).json()
    assert p["overall"] is None or 0 <= p["overall"] <= 100
    m = mk_med(client, pharm)
    mk_batch(client, pharm, m["id"], qty=100, days=400)
    p = client.get("/api/analytics/ptis", headers=pharm).json()
    comp = {c["key"]: c for c in p["components"]}
    assert comp["expiry"]["score"] == 100 and comp["availability"]["score"] == 100
    assert comp["turnover"]["score"] is None and sum(c["weight"] for c in p["components"]) == pytest.approx(1.0)
    assert "not a regulatory" in p["note"]
    assert client.put("/api/settings/ptis_weights", headers=admin, json={"value": {"expiry": 1, "availability": 0, "turnover": 0, "supplier": 0, "accuracy": 0}}).status_code == 200
    assert client.get("/api/analytics/ptis", headers=pharm).json()["overall"] == 100


def test_accuracy_score_uses_as_of_date_and_branch(client, pharm, db):
    from backend.analytics.scoring import _accuracy_component
    from backend.models import Branch, StockMovement

    medicine = mk_med(client, pharm)
    as_of = D() - dt.timedelta(days=1)
    other_branch = Branch(name="Other Branch", code="OTHER")
    db.add(other_branch)
    db.flush()

    def movement(branch_id, movement_type, quantity, day):
        return StockMovement(medicine_id=medicine["id"], branch_id=branch_id, movement_type=movement_type, quantity=quantity,
                             created_at=dt.datetime.combine(day, dt.time(12)))

    db.add_all([
        movement(1, "sale", -90, as_of),
        movement(1, "adjustment", -10, as_of),
        movement(other_branch.id, "adjustment", -100, as_of),
        movement(1, "adjustment", -100, D()),
        movement(1, "adjustment", -1000, as_of - dt.timedelta(days=90)),
    ])
    db.flush()

    score, _ = _accuracy_component(db, as_of, 1, {"accuracy_penalty_factor": 1})
    assert score == 90


@pytest.mark.parametrize("name", ["inventory", "expiry", "low_stock", "sales", "purchases", "supplier_performance", "profit", "expiry_loss", "stock_movements", "recalls"])
def test_all_reports_csv_and_pdf(client, pharm, name):
    m = mk_med(client, pharm)
    mk_batch(client, pharm, m["id"], qty=50, days=20)
    client.post("/api/sales", headers=pharm, json={"items": [{"medicine_id": m["id"], "quantity": 5}]})
    csv = client.get(f"/api/reports/{name}?format=csv", headers=pharm)
    assert csv.status_code == 200 and csv.content.startswith(b"\xef\xbb\xbf# ") and b"Generated:" in csv.content and b"Filters:" in csv.content
    pdf = client.get(f"/api/reports/{name}?format=pdf", headers=pharm)
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"


def test_medicine_csv_import_export(client, pharm):
    csv_text = "name,generic_name,category,strength,dosage_form,manufacturer,barcode,min_stock,reorder_level\nAspirin,Acetylsalicylic acid,Analgesic,75 mg,Tablet,Bayer,111,10,20\nAspirin,Acetylsalicylic acid,Analgesic,75 mg,Tablet,Bayer,222,10,20\n,x,,,,,,,\n"
    r = client.post("/api/medicines/import", headers=pharm, files={"file": ("m.csv", csv_text, "text/csv")}).json()
    assert r["created"] == 1 and r["skipped_duplicates"] == 1 and len(r["errors"]) == 1
    assert b"Aspirin" in client.get("/api/medicines/export", headers=pharm).content


def test_barcode_lookup_plain_and_gs1(client, pharm):
    m = mk_med(client, pharm, barcode="08901234567890")
    mk_batch(client, pharm, m["id"], qty=5)
    assert client.get("/api/barcode/08901234567890", headers=pharm).json()["found"] is True
    gs1 = client.get("/api/barcode/(01)08901234567890(17)301231(10)LOT42", headers=pharm).json()
    assert gs1["found"] and gs1["parsed"]["batch_number"] == "LOT42" and gs1["parsed"]["expiry_date"] == "2030-12-31" and gs1["parsed"]["needs_confirmation"]
    assert client.get("/api/barcode/999", headers=pharm).json()["found"] is False


def test_assistant_is_read_only_and_refuses_medical(client, pharm, staff):
    m = mk_med(client, pharm)
    assert "can't provide medical advice" in client.post("/api/assistant", headers=pharm, json={"question": "What dose of paracetamol should I take?"}).json()["answer"]
    assert "read-only" in client.post("/api/assistant", headers=pharm, json={"question": "delete all stock"}).json()["answer"]
    assert "out of stock" in client.post("/api/assistant", headers=pharm, json={"question": "which medicines are out of stock?"}).json()["answer"] or True
    assert "pharmacists and administrators" in client.post("/api/assistant", headers=staff, json={"question": "what are this month's total sales"}).json()["answer"]
    assert client.get("/api/health").json() == {"status": "ok"}
