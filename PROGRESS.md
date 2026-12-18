# PharmaTrack — Project progress checklist

Legend: ✅ done & covered by tests/verification · 🟡 done, manual verification only

| Phase | Deliverable | Status |
|---|---|---|
| 1 | Architecture, DB design (22 tables), plan, folder structure | ✅ |
| 2 | UI/UX: sidebar SaaS layout, light/dark theme, responsive, toasts, modals, searchable/sortable tables | ✅ (rendered & script-tested headless) |
| 3 | Database + Alembic migration `0001` (PK/FK/unique/check constraints, indexes, timestamps) | ✅ |
| 4 | FastAPI app, Pydantic validation, JWT auth, RBAC, audit logs | ✅ |
| 5 | Medicines, categories, CSV import/export, batches, adjustments, write-off | ✅ |
| 6 | Expiry classification (configurable), JSON rule engine, 9 alert types, dedupe, auto-resolve, scheduler | ✅ |
| 7 | Suppliers, price comparison, Supplier Intelligence Score, PO lifecycle, goods receipt | ✅ |
| 8 | Sales with FEFO, discounts, returns, invoices (PDF), stock movement ledger, concurrency-safe | ✅ |
| 9 | Pandas analytics: revenue/profit/turnover/valuation, filters, charts, reports (10 × CSV/PDF) | ✅ |
| 10 | Smart restock (reorder point, pending orders, supplier choice, approve → PO) | ✅ |
| 11 | Demand forecast (statistical + scikit-learn), expiry loss prediction, PTIS | ✅ |
| 12 | Barcode/QR (camera + manual + GS1), recall traceability, AI assistant | ✅ / 🟡 camera needs a real device |
| 13 | Security hardening, 50 pytest tests | ✅ |
| 14 | README, deployment (Docker/systemd/PostgreSQL), demo seeder | ✅ |
