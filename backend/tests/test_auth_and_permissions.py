from backend.tests.conftest import PW, login, mk_med


def test_login_success_and_failure(client):
    assert client.post("/api/auth/login", json={"username": "admin", "password": "wrong"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "nobody", "password": "x"}).status_code == 401
    assert login(client, "admin", "AdminPass123")


def test_protected_endpoints_require_token(client):
    assert client.get("/api/medicines").status_code == 401
    assert client.get("/api/medicines", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_passwords_are_hashed(db):
    from backend.models import User
    from sqlalchemy import select
    u = db.scalar(select(User).where(User.username == "pharm"))
    assert u.password_hash != PW and u.password_hash.startswith("$2")


def test_role_permissions(client, admin, pharm, staff):
    assert client.get("/api/users", headers=admin).status_code == 200
    assert client.get("/api/users", headers=pharm).status_code == 403
    assert client.get("/api/users", headers=staff).status_code == 403
    assert client.get("/api/sales", headers=staff).status_code == 403            # staff cannot access sales
    assert client.get("/api/analytics/sales-profit", headers=staff).status_code == 403
    assert client.get("/api/reports/sales", headers=staff).status_code == 403    # financial report
    assert client.get("/api/reports/inventory", headers=staff).status_code == 200
    assert client.post("/api/alerts/run", headers=staff).status_code == 403


def test_user_management_and_password_policy(client, admin):
    bad = client.post("/api/users", headers=admin, json={"username": "newu", "full_name": "New U", "email": "n@t.io", "password": "short", "role": "pharmacist"})
    assert bad.status_code == 422
    ok = client.post("/api/users", headers=admin, json={"username": "newu", "full_name": "New U", "email": "n@t.io", "password": "Str0ngPass1", "role": "pharmacist"})
    assert ok.status_code == 201
    assert login(client, "newu", "Str0ngPass1")


def test_change_password_and_profile(client, pharm):
    assert client.post("/api/auth/change-password", headers=pharm, json={"current_password": "bad", "new_password": "NewPass123"}).status_code == 400
    assert client.post("/api/auth/change-password", headers=pharm, json={"current_password": PW, "new_password": "NewPass123"}).status_code == 200
    assert login(client, "pharm", "NewPass123")
    assert client.put("/api/auth/me", headers=pharm, json={"full_name": "Pat Pharm", "email": "pat@t.io"}).json()["full_name"] == "Pat Pharm"
    assert any(a["action"] == "auth.password_change" for a in client.get("/api/auth/my-activity", headers=pharm).json())


def test_deactivated_user_cannot_use_token(client, admin, pharm):
    uid = [u for u in client.get("/api/users", headers=admin).json() if u["username"] == "pharm"][0]["id"]
    client.put(f"/api/users/{uid}", headers=admin, json={"is_active": False})
    assert client.get("/api/medicines", headers=pharm).status_code == 401


def test_dashboard_hides_revenue_from_inventory_staff(client, pharm, staff):
    assert client.get("/api/dashboard", headers=pharm).json()["kpis"]["monthly_revenue"] is not None
    k = client.get("/api/dashboard", headers=staff).json()["kpis"]
    assert k["monthly_revenue"] is None and k["monthly_purchases"] is None
