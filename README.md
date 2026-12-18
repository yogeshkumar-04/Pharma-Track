# PharmaTrack — Smart Pharmacy Inventory, Expiry Risk Alert & Supplier Restock Analyzer

A complete, working pharmacy-management web application: **FastAPI + SQLAlchemy + SQLite (PostgreSQL-ready)** backend,
**vanilla HTML/CSS/JavaScript + Chart.js** frontend, Pandas/NumPy/scikit-learn analytics, JSON rule engine, JWT auth with
role-based access, CSV/PDF reports, barcode/QR scanning and a read-only AI data assistant.

> All dashboard values, analytics, scores and forecasts are calculated from recorded database transactions — nothing is hard-coded.
> Demo data exists **only** if you run the seeder, and the UI then shows a clear "DEMO ENVIRONMENT" banner.

---------------------------------------------------------------------------------------------------

## 1. Quick start (5 minutes)

Requirements: **Python 3.10+** (developed on 3.12). No Node.js needed — Chart.js and the QR scanner library are vendored in `frontend/assets/vendor`.

```bash
cd PharmaTrack
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env                                     # Windows: copy .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"   # paste the output as SECRET_KEY in .env
# optional: set ADMIN_PASSWORD in .env. If left empty a random admin password is printed ONCE at first start.

uvicorn backend.main:app --reload
```

Open **http://localhost:8000** and sign in as `admin` (password from `.env`, or the one printed in the console).
Interactive API docs: **http://localhost:8000/docs** (use *Authorize* with the token from `POST /api/auth/login`).

On first start the app applies the Alembic migration, creates the roles, a default branch (`MAIN`) and the admin user.
Your database starts **empty** — add medicines/suppliers or import a CSV.

### Optional: load the clearly-labelled demo data set
```bash
python -m backend.seed_demo          # 25 medicines, 4 suppliers, ~6 months of purchases & sales
```
It prints one password for the demo users `pharmacist` and `staff` (or set `DEMO_PASSWORD`). Use a fresh database (`--force` adds to an existing one).

### Run the tests
```bash
python -m pytest backend/tests -q       # 50 tests
```

---------------------------------------------------------------------------------------------------

## 2. Architecture

```
Browser (HTML/CSS/vanilla JS, Chart.js)  ──fetch + JWT──►  FastAPI routes  ──►  services (business rules, transactions)
                                                                         └──►  analytics (Pandas/NumPy/sklearn)
                                                                         └──►  rules engine (JSON) ◄── APScheduler
                                                                    SQLAlchemy ORM ──► SQLite  (→ PostgreSQL via DATABASE_URL)
```

| Folder | Responsibility |
|---|---|
| `frontend/` | 16 pages + shared `js/core.js` (API client, tables, forms, modals, charts, layout). No framework. No inline scripts (strict CSP). |
| `backend/routes/` | Thin REST controllers with role checks and Pydantic validation. |
| `backend/services/` | Stock rules: FEFO allocation, sales/returns, purchasing & receiving, recalls, rule engine, reports, assistant, backup. |
| `backend/analytics/` | Pandas frames, sales/profit, expiry-risk, restock analyzer, forecasting, supplier score & PTIS. |
| `backend/rules/default_rules.json` | Default alert-rule configuration (editable in the UI, stored in `system_settings`). |
| `migrations/` | Alembic (`0001_initial_schema`). |
| `backend/tests/` | pytest suite (50 tests). |

### Key engineering decisions
* **Stock integrity.** Stock is only increased by *goods receipts* (or audited manual entry/adjustment) and decreased by sales/adjustments/write-offs.
  Every change writes a `stock_movements` ledger row. Decrements use an atomic conditional `UPDATE … WHERE available_qty >= :q`, a `CHECK (available_qty >= 0)` constraint,
  and an in-process lock (SQLite has no row locks; PostgreSQL additionally uses `SELECT … FOR UPDATE`). A concurrency test proves no oversell.
* **Expiry.** A batch is *expired* when `expiry_date < today` (a batch expiring today is still sellable, classified *critical*). Thresholds (30/60/90) are configurable.
  Expired, recalled and zero-stock batches are never eligible for sale (FEFO picks the earliest-expiring eligible batch first).
* **Historical reconstruction.** Past inventory value / PTIS history is rebuilt from the movement ledger, so turnover and monthly PTIS history are real, not invented.
* **Money** is stored as `Float` rounded to 2 dp for simplicity; switch columns to `Numeric(12,2)` before a strict-accounting production deployment.
* **Never fabricates results:** forecasts return `insufficient_data` (with reasons) when history is too short; PTIS/supplier components without data are shown as `n/a` and weights are re-normalised.

---------------------------------------------------------------------------------------------------

## 3. Roles & permissions

| Capability | Admin | Pharmacist | Inventory Staff |
|---|:-:|:-:|:-:|
| Dashboard (revenue/profit hidden for staff) | ✔ | ✔ | ✔ (no financials) |
| Medicines / batches: view, add, edit, adjust (reason required) | ✔ | ✔ | ✔ |
| Archive medicine, edit batch prices/dates, write-off expired/recalled stock | ✔ | ✔ | — |
| Sales, returns, invoices | ✔ | ✔ | — |
| Create PO / submit / receive goods | ✔ | ✔ | ✔ |
| Approve / cancel PO, approve Smart-Restock orders | ✔ | ✔ | — |
| Suppliers: add/edit (rating changes: admin/pharmacist only) | ✔ | ✔ | ✔ |
| Recalls: register / close / release | ✔ | ✔ | view only |
| Analytics, forecast, PTIS, financial reports | ✔ | ✔ | — |
| Operational reports (inventory, expiry, low-stock, stock movements, recalls) | ✔ | ✔ | ✔ |
| Alerts: read | ✔ | ✔ | ✔ (resolve: admin/pharmacist) |
| Users, settings/rules, audit log, backups, branches | ✔ | — | — |

---------------------------------------------------------------------------------------------------

## 4. Modules → where to find them

| # | Module | UI page | API prefix |
|---|---|---|---|
| 1 | Dashboard | `dashboard.html` | `/api/dashboard` |
| 2 | Medicine inventory (CRUD, CSV import/export, duplicate prevention) | `inventory.html` | `/api/medicines`, `/api/categories` |
| 3 | Batches & expiry (multi-batch, FEFO, configurable thresholds) | `batches.html` | `/api/batches` |
| 4 | Automated alerts (9 types, JSON rules, de-dup, history, scheduler) | `alerts.html` | `/api/alerts`, `/api/settings/rules` |
| 5 | Suppliers & Supplier Intelligence Score | `suppliers.html` | `/api/suppliers` |
| 6 | Purchase orders & goods receipt | `purchases.html` | `/api/purchase-orders` |
| 7 | Smart restock analyzer (+ approve → PO) | `restock.html` | `/api/restock` |
| 8 | Sales, returns, invoices (PDF) | `sales.html` | `/api/sales` |
| 9 | Sales & profit analytics | `analytics.html` (tab 1) | `/api/analytics/sales-profit` |
| 10 | Expiry loss (exposure vs. estimated vs. realized) | `expiry.html` | `/api/analytics/expiry-risk` |
| 11 | Demand forecasting (MA, exp. smoothing, weekday profile, scikit-learn Ridge) | `analytics.html` (tab 2) | `/api/analytics/forecast` |
| 12 | PharmaTrack Intelligence Score (PTIS) | `analytics.html` (tab 3) | `/api/analytics/ptis` |
| 13 | Recall & traceability | `recalls.html` | `/api/recalls` |
| 14 | Barcode / QR scanning (camera + manual, GS1 parser) | `scan.html` | `/api/barcode/{code}`, `/api/batches/{id}/label` |
| 15 | AI assistant (read-only, verified data) | `assistant.html` | `/api/assistant` |
| 16 | Reports (10 reports × CSV/PDF) | `reports.html` | `/api/reports/{name}` |

### Formulas (all visible in the UI and configurable under *Administration → Settings*)
* **Reorder point** = avg daily demand × supplier lead time + safety stock (safety = z·σ·√lead with ≥14 days of data, else 3 days of demand). Effective ROP = max(ROP, medicine reorder level).
* **Recommended order qty** = target stock − projected stock, where projected = sellable stock + quantity already on order (pending approval / ordered / partially received).
  Target = max(demand × (lead + cover days) + safety, ROP + min stock). Nothing is recommended while projected stock is above the ROP.
* **Supplier score** = weighted blend of punctuality (30%), price competitiveness (20%), order accuracy (20%), quality & documentation (15%), reliability (15%).
* **PTIS** = expiry management 25% · stock availability 25% · inventory turnover 20% · supplier reliability 15% · record accuracy 15%. Internal indicator only — *not* a regulatory/clinical certification.
* **Expiry loss** — *Exposure* = cost of at-risk stock; *Estimated loss* = units projected unsold by expiry at recent demand × cost; *Realized loss* = recorded write-offs. The app never suggests selling stock just to avoid expiry.

### Barcode notes
Camera scanning uses `html5-qrcode` (needs **HTTPS or localhost**); manual entry always works. Plain barcodes are matched to `medicines.barcode`.
GS1 element strings (`(01)GTIN(17)YYMMDD(10)LOT` or raw FNC1 form) are parsed, but batch/expiry are **suggestions that must be confirmed** — not every barcode carries them.
`GET /api/batches/{id}/label` returns a QR label (`PT|medicine|batch|expiry`).

### AI assistant
Answers come from fixed, read-only database queries. It refuses medical/dosing questions and cannot change stock.
If `ANTHROPIC_API_KEY` is set, Claude only *rephrases* the already-verified data; without a key the built-in answer is used.

---------------------------------------------------------------------------------------------------

## 5. Security checklist (implemented)
bcrypt password hashing · JWT bearer auth (expiry configurable) · role-based authorization on every endpoint · Pydantic validation on all inputs · SQLAlchemy parameterised queries (no string SQL)
· CORS allow-list · generic 500 errors (details only in server logs) · secrets only via `.env` · login failures audited, no user enumeration · security headers + strict CSP
· audit log for stock changes, sales, recalls, PO transitions, settings, logins · daily automatic SQLite backup + manual backup · soft-archive instead of hard-delete.

Production hardening you should still do: serve over **HTTPS**, set a strong persistent `SECRET_KEY`, restrict `CORS_ORIGINS`, add login rate-limiting at the reverse proxy,
and consider moving the JWT from `localStorage` to an HttpOnly cookie if your threat model requires it.

---------------------------------------------------------------------------------------------------

## 6. Deployment

### Docker
```bash
docker build -t pharmatrack .
docker run -d -p 8000:8000 --env-file .env -v $(pwd)/data:/app/data -v $(pwd)/backups:/app/backups pharmatrack
```

### Linux server (systemd + nginx)
1. Install Python, create venv, `pip install -r requirements.txt`, create `.env` (strong `SECRET_KEY`, `ADMIN_PASSWORD`, `CORS_ORIGINS=https://your.domain`).
2. Run with **one** worker process (the scheduler runs in-process; for multiple workers set `ENABLE_SCHEDULER=false` on all but one):
   `uvicorn backend.main:app --host 127.0.0.1 --port 8000 --workers 1`
3. Put nginx in front with TLS (Let's Encrypt) and `proxy_pass http://127.0.0.1:8000;`.

### Moving to PostgreSQL
```bash
pip install "psycopg[binary]"
# .env:  DATABASE_URL=postgresql+psycopg://user:password@localhost:5432/pharmatrack
alembic upgrade head        # (also runs automatically at startup when AUTO_MIGRATE=true)
```
To migrate existing SQLite data use `pgloader` or export/import per table. Backups for PostgreSQL: use `pg_dump` (the built-in backup button supports SQLite only).

---------------------------------------------------------------------------------------------------

## 7. Known limitations / suggested next steps
* Single-process scheduler and in-process stock lock (fine for one pharmacy; PostgreSQL row locks cover multi-process safety for sales).
* Branch support is in the data model and filters (`branch_id`), but the UI works on the default branch; a branch switcher and inter-branch transfers are the next step.
* Monthly seasonality in forecasts needs ≥12 months of history; until then only weekday patterns are reported.
* Statutory pharmacy rules differ by jurisdiction (e.g. schedule H/H1 registers, e-invoicing/GST formats): invoices here are simple receipts and **not** a compliance system.
* PTIS history is reconstructed from the movement ledger; recall status over time is approximated by current batch status.
