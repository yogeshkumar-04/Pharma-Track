import datetime as dt
import os
import tempfile

_tmp = tempfile.mkdtemp()
os.environ.update(DATABASE_URL=f"sqlite:///{_tmp}/test.db", SECRET_KEY="test-secret-key-for-pytest-only-0123456789", ENABLE_SCHEDULER="false",
                  AUTO_MIGRATE="false", ADMIN_PASSWORD="AdminPass123", ANTHROPIC_API_KEY="")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from backend.auth import hash_password  # noqa: E402
from backend.database import Base, SessionLocal, engine  # noqa: E402
from backend.main import app, bootstrap  # noqa: E402
from backend.models import Role, User  # noqa: E402

PW = "Passw0rd123"


@pytest.fixture()
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    bootstrap()
    with SessionLocal() as s:
        for uname, role in (("pharm", "pharmacist"), ("staff", "inventory_staff")):
            rid = s.scalar(select(Role.id).where(Role.name == role))
            s.add(User(username=uname, full_name=uname.title() + " User", email=f"{uname}@t.io", password_hash=hash_password(PW), role_id=rid))
        s.commit()
    with SessionLocal() as s:
        yield s


@pytest.fixture()
def client(db):
    with TestClient(app) as c:
        yield c


def login(client, user, pw=PW):
    r = client.post("/api/auth/login", json={"username": user, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture()
def admin(client):
    return login(client, "admin", "AdminPass123")


@pytest.fixture()
def pharm(client):
    return login(client, "pharm")


@pytest.fixture()
def staff(client):
    return login(client, "staff")


D = dt.date.today


def mk_med(client, h, name="Paracetamol", **kw):
    body = {"name": name, "strength": "500 mg", "dosage_form": "Tablet", "manufacturer": "Acme", "min_stock": 10, "reorder_level": 20, **kw}
    r = client.post("/api/medicines", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def mk_batch(client, h, med_id, number="B1", days=200, qty=100, buy=5.0, sell=8.0, **kw):
    body = {"medicine_id": med_id, "batch_number": number, "expiry_date": (D() + dt.timedelta(days=days)).isoformat(), "purchase_price": buy, "selling_price": sell, "quantity": qty, **kw}
    r = client.post("/api/batches", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def mk_supplier(client, h, name="Sup A"):
    r = client.post("/api/suppliers", json={"name": name}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()
