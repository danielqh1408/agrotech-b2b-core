# AgroSync (`agrotech-b2b-core`)

> [!NOTE]
> **Project Status — Academic Case Study & Work in Progress (Non-Commercial):**
> **AgroSync** (`agrotech-b2b-core`) is an independent **software architecture case study and active work-in-progress (WIP) engineering prototype**. It is developed strictly for academic, architectural research, and portfolio demonstration purposes. It is **not** a commercial product, active SaaS offering, or proprietary commercial intellectual property.

---

## Overview & Engineering Objectives

**AgroSync** is a multi-tenant B2B agricultural operations, biological traceability, and cost-accounting core designed around rural production constraints in Colombia (initially targeting bovine breeding and fattening cycles in Colombian Pesos, `COP`).

Agricultural operations routinely lose unit-economic visibility due to binary floating-point rounding drift, disconnected stock and expense records, double-counted internal calf transfers (`BREEDING -> FATTENING`), erased sunk costs after livestock mortality, and intermittent rural connectivity causing duplicate write submissions. At the same time, early-stage rural software architectures often over-provision distributed brokers and microservices that exceed viable infrastructure budgets.

This project investigates and implements an end-to-end engineering solution to those problems under strict architectural constraints:

1. **Hexagonal Modular Monolith with Statically Enforced Boundaries:** Four domain bounded contexts (`identity`, `production`, `inventory`, `finance`) run in a single deployable FastAPI process. Cross-module imports are restricted strictly to public `contracts/` packages or `shared/` kernel primitives and verified on every build with `import-linter`. Domain layers remain 100% pure Python with zero framework imports (`fastapi`, `sqlalchemy`, `pydantic`, `asyncpg`).
2. **Five-Schema PostgreSQL 16 Isolation & Fail-Closed Multi-Tenancy:** Database persistence is partitioned across five isolated schemas (`identity`, `production`, `inventory`, `finance`, `shared_outbox`) with **zero cross-schema foreign keys and zero cross-schema SQL `JOIN`s**. Every tenant-scoped table enforces `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` backed by transaction-scoped `SET LOCAL app.current_organization_id` (`TenantUnitOfWork`) for safe execution over PgBouncer transaction pooling (`statement_cache_size=0`).
3. **Deterministic `Decimal` Financial & Biological Arithmetic:** Monetary (`MoneyCOP`), mass (`WeightKg`), and stock (`Quantity`) calculations execute exclusively in base-10 `decimal.Decimal` (`ROUND_HALF_UP`, `0.0001` internal scale, `0.01` COP reporting scale). Binary `float` and `bool` numeric inputs are rejected with `TypeError` in the domain kernel and `422 Unprocessable Content` at the HTTP schema boundary.
4. **Immutable Ledgers, Client Idempotency & Zero-Broker Outbox:** Biological events, inventory movements, and outbox tables are protected by PostgreSQL `BEFORE UPDATE OR DELETE` append-only triggers. Write endpoints enforce `(organization_id, client_event_id)` deduplication for safe retries, and cross-context synchronization (`inventory.consumed.v1 -> finance`) runs through an in-process transactional outbox (`InProcessOutboxPump`) compatible with `$0 COP` free-tier hosting (Cloudflare Pages + Render Free + Neon Serverless PostgreSQL 16).
5. **Open/Closed Vertical Extensibility (`ProductionVerticalPort`):** Sector-specific biological rules and KPIs are encapsulated behind pure-Python strategy implementations (`BovineBreedingStrategy`, `BovineFatteningStrategy`), enabling future verticals (`AQUACULTURE`, `CROP`) without altering core lot or financial ledgers.

---

## System Topology & Bounded Contexts

```mermaid
flowchart TD
    PWA["React 18 + Vite PWA (es-CO UI / Idempotent Mutation Client)"]
    API["FastAPI Composition Root (backend/src/main.py)"]

    subgraph Monolith["Hexagonal Modular Monolith (Enforced by .importlinter)"]
        ID["identity — Auth, RBAC & JWT"]
        PROD["production — Farms, Lots & Biological Ledger"]
        INV["inventory — SKUs, CPP Valuation & Stock Ledger"]
        FIN["finance — Lot Expenses, Linear CAPEX & Break-Even"]
        OUT["shared/outbox — OutboxWriter & InProcessOutboxPump"]
    end

    subgraph PG["PostgreSQL 16 (PgBouncer Pooled Runtime + Fail-Closed RLS)"]
        S_ID[("schema: identity")]
        S_PROD[("schema: production")]
        S_INV[("schema: inventory")]
        S_FIN[("schema: finance")]
        S_OUT[("schema: shared_outbox")]
    end

    PWA -->|"HTTPS JSON + client_event_id"| API
    API --> ID & PROD & INV & FIN
    INV -.->|"ProductionQueryPort (contracts)"| PROD
    FIN -.->|"ProductionQueryPort (contracts)"| PROD
    PROD & INV -->|"Stage in same TX"| OUT
    OUT -->|"inventory.consumed.v1"| FIN

    ID --> S_ID
    PROD --> S_PROD
    INV --> S_INV
    FIN --> S_FIN
    OUT --> S_OUT
```

| Bounded Context | PostgreSQL Schema | Owned Tables | Core Responsibility |
| :--- | :--- | :--- | :--- |
| `identity` | `identity` | `organizations`, `users`, `organization_members` | Multi-tenant organization registration (Colombian NIT), Argon2id password hashing, access/refresh JWT lifecycle, and role-based access control (`OWNER`, `MANAGER`, `OPERATOR`). |
| `production` | `production` | `farms`, `production_lots`, `livestock_events` | Farm registry (DANE municipality validation), `BREEDING` and `FATTENING` lot lifecycles, append-only biological event ledger, atomic dual-lot weaning transfers (deterministic ascending UUID locking), and pre-auction quantity reservations. |
| `inventory` | `inventory` | `inventory_items`, `inventory_movements` | Supply catalog, append-only purchase/consumption/adjustment movements, Weighted Moving Average Cost (CPP) calculation, optimistic `version` locking, and transactional staging of `inventory.consumed.v1`. |
| `finance` | `finance` | `lot_expenses`, `capex_assets` | Direct lot expenses (including unpaid family/operator labor hours), automated expense mirroring from `inventory.consumed.v1`, 30-day commercial linear CAPEX daily amortization (`BY_HEAD_COUNT` / `EQUAL_PER_LOT`), break-even metrics, mortality loss reporting, and sale margin simulation. |
| `shared` | `shared_outbox` | `outbox_events`, `outbox_deliveries` | Domain value objects (`MoneyCOP`, `WeightKg`, `Quantity`), `TenantUnitOfWork` (`SET LOCAL` RLS), fail-closed `shared_outbox.current_org_id()`, append-only ledger trigger function, and `InProcessOutboxPump`. |

---

## Core Domain & Accounting Invariants

- **Weighted Moving Average Cost (CPP):** Purchases recalculate unit cost at 4-decimal precision (`((Q_prev * C_prev) + (Q_in * C_in)) / (Q_prev + Q_in)`). Lot consumptions decrement stock at current `C_prev` without mutating unit cost and stage an `inventory.consumed.v1` event within the same database transaction.
- **Linear CAPEX Proration:** Capital assets amortize over `useful_life_months * 30` commercial days (`daily_capex_cop = initial_cost_cop / life_days`), assigning daily shares either `100%` to a designated `target_lot_id` or prorated across active farm lots via `BY_HEAD_COUNT` or `EQUAL_PER_LOT`.
- **Breeding vs. Fattening Break-Even & Cost Conservation:**
  - `BREEDING` lots compute unit break-even per weaned calf (`total_cumulative_cost / weaned_head_count`), offsetting net cycle costs with `CULL_SALE` proceeds.
  - `FATTENING` lots compute unit break-even per active head, biomass break-even per live kilogram (`total_cumulative_cost / current_total_weight_kg`), and Average Daily Gain (`ADG`).
  - Internal `BREEDING -> FATTENING` transfers move `k * breeding_unit_cost_cop` from the source breeding lot to the destination fattening lot using deterministic UUIDv5 idempotency keys, conserving organization-wide total cost without double counting.
- **Mortality Sunk-Cost Absorption:** `DEATH` events reduce `current_head_count` without deleting accumulated lot expenses; surviving heads absorb 100% of cumulative cost while chronological economic loss (`deaths * pre_death_unit_cost_cop`) is computed separately for operational reporting.
- **Pre-Auction Quantity Conservation:** Database `CHECK` constraints and domain entities enforce `available_quantity + committed_quantity = current_head_count` across `UNLOCKED`, `RESERVED`, and `LOCKED` market states with optimistic concurrency (`version`).

Full mathematical definitions and SQL enforcement rules are documented in [`docs/DOMAIN_INVARIANTS.md`](docs/DOMAIN_INVARIANTS.md) and [`docs/DATABASE_AND_RLS.md`](docs/DATABASE_AND_RLS.md).

---

## Technology Stack

- **Backend:** Python 3.12+, FastAPI, Uvicorn, SQLAlchemy 2.0 (`asyncio`), `asyncpg`, Alembic, Pydantic v2 (`pydantic-settings`), `argon2-cffi` (Argon2id), `PyJWT`.
- **Database:** PostgreSQL 16 (5 isolated schemas, `FORCE ROW LEVEL SECURITY`, PL/pgSQL append-only triggers, least-privilege `NOBYPASSRLS` runtime roles compatible with Neon PgBouncer).
- **Frontend (PWA Shell):** React 18, TypeScript 5.7 (`strict`), Vite 6, Tailwind CSS 3, `vite-plugin-pwa` (Workbox static precaching, cold-start `/health` warmup with `AbortController`, client-generated `client_event_id` mutation envelopes, isolated `es-CO` UI dictionary).
- **Static Analysis & Verification:** `ruff`, `mypy --strict` (with `pydantic.mypy`), `import-linter`, `pytest` + `pytest-asyncio` + `httpx`, `tsc --noEmit`.

---

## HTTP API Surface

| Context | Method & Path | Access Roles | Purpose |
| :--- | :--- | :--- | :--- |
| **Health** | `GET /health` | Public | Container readiness and PWA cold-start warmup probe. |
| **Identity** | `POST /api/v1/auth/register` | Public | Register organization (`NIT`), owner account, access JWT, and HTTP-only refresh cookie. |
| | `POST /api/v1/auth/login` | Public | Authenticate member and issue access JWT + refresh cookie. |
| | `POST /api/v1/auth/refresh` | Cookie | Rotate session tokens from HTTP-only refresh cookie. |
| | `POST /api/v1/auth/logout` | Public | Clear refresh token cookie. |
| | `GET /api/v1/auth/me` | Authenticated | Inspect active `TenantActor` and organization context. |
| **Production** | `POST /api/v1/farms` | `OWNER`, `MANAGER` | Register farm with sector type and 5-digit DANE municipality code. |
| | `GET /api/v1/farms` | All Roles | List tenant farms under RLS scope. |
| | `POST /api/v1/lots` | `OWNER`, `MANAGER` | Open `BREEDING` or `FATTENING` production lot. |
| | `GET /api/v1/lots` | All Roles | Filter lots by `farm_id`, `lot_type`, or `status`. |
| | `GET /api/v1/lots/{lot_id}` | All Roles | Retrieve lot state and chronological biological ledger. |
| | `GET /api/v1/lots/{lot_id}/events` | All Roles | List immutable biological events for a lot. |
| | `POST /api/v1/lots/{lot_id}/events` | All Roles | Record idempotent biological event (`BIRTH`, `WEIGHING`, `DEATH`, `WEANING`, `PURCHASE_IN`, `SALE_OUT`, `CULL_SALE`). |
| | `POST /api/v1/lots/transfers` | `OWNER`, `MANAGER` | Execute atomic `BREEDING -> FATTENING` weaned-calf transfer. |
| | `POST /api/v1/lots/{lot_id}/close` | `OWNER`, `MANAGER` | Close depleted/completed lot with optimistic version check. |
| **Inventory** | `POST /api/v1/inventory/items` | `OWNER`, `MANAGER` | Register SKU, unit of measure, and low-stock threshold. |
| | `GET /api/v1/inventory/items` | All Roles | List inventory balances and CPP valuations (`low_stock_only` filter). |
| | `GET /api/v1/inventory/items/{item_id}` | All Roles | Retrieve SKU balance and movement history. |
| | `GET /api/v1/inventory/items/{item_id}/movements` | All Roles | List immutable movements for an item. |
| | `POST /api/v1/inventory/items/{item_id}/purchases` | `OWNER`, `MANAGER` | Record stock purchase and recalculate CPP unit cost. |
| | `POST /api/v1/inventory/items/{item_id}/consumptions` | All Roles | Consume stock against an active lot and stage `inventory.consumed.v1`. |
| | `POST /api/v1/inventory/items/{item_id}/adjustments` | `OWNER`, `MANAGER` | Record audited positive/negative stock adjustment. |
| **Finance** | `POST /api/v1/finance/expenses` | All Roles | Record direct lot expense (`FEED`, `MEDICINE`, `VETERINARY`, `LABOR`, `UNPAID_LABOR`, `TRANSPORT`, `OTHER`). |
| | `GET /api/v1/finance/lots/{lot_id}/expenses` | All Roles | Query lot expenses filtered by category and date range. |
| | `POST /api/v1/finance/capex-assets` | `OWNER`, `MANAGER` | Register linear-amortization CAPEX asset and allocation policy. |
| | `GET /api/v1/finance/capex-assets` | All Roles | List tenant CAPEX assets. |
| | `POST /api/v1/finance/capex-assets/{asset_id}/deactivate` | `OWNER`, `MANAGER` | Deactivate CAPEX asset with optimistic version check. |
| | `GET /api/v1/finance/lots/{lot_id}/summary` | All Roles | Compute lot cost breakdown, prorated CAPEX, break-even, and mortality impact. |
| | `POST /api/v1/finance/lots/{lot_id}/simulate-margin` | All Roles | Simulate sale revenue, profit/loss, and margin (`PER_HEAD` or `PER_KG`). |

---

## Repository Structure & Architecture Docs

```text
.
├── .env.example                      # Non-secret environment template (POOLED_DB_URL vs DIRECT_DB_URL)
├── AGENTS.md                         # Architectural laws, SOLID gates, and engineering changelog
├── docs/
│   ├── MODULE_INDEX.md               # Bounded context map and complete file inventory
│   ├── ARCHITECTURE.md               # Hexagonal layering, $0 COP runtime topology, outbox lifecycle
│   ├── DOMAIN_INVARIANTS.md          # Decimal precision, CPP, CAPEX, break-even, mortality formulas
│   ├── DATABASE_AND_RLS.md           # 5-schema isolation, fail-closed RLS, triggers, Neon roles
│   └── adr/
│       └── 001-modular-monolith-zero-cost.md
├── backend/
│   ├── .importlinter                 # Static hexagonal & pure-domain boundary contracts
│   ├── alembic/                      # Direct-connection DDL migrations (5 schemas + RLS + triggers)
│   ├── scripts/
│   │   └── provision_neon_runtime_role.sql
│   ├── src/
│   │   ├── main.py                   # FastAPI composition root & lifespan outbox drain
│   │   ├── shared/                   # Kernel value objects, TenantUnitOfWork, transactional outbox
│   │   └── modules/                  # identity/, production/, inventory/, finance/
│   └── tests/unit/                   # Domain, adapter, use-case, and HTTP contract test suites
└── frontend/
    └── src/                          # React + TypeScript PWA shell, idempotent API client, es-CO copy
```

---

## Local Setup & Verification

### 1. Environment Configuration
Copy `.env.example` to `.env` at the repository root and configure your PostgreSQL 16 connection strings and development JWT key:
- `DIRECT_DB_URL`: Direct PostgreSQL connection used **exclusively** by Alembic migrations (`neondb_owner` or schema owner).
- `POOLED_DB_URL`: Runtime connection used by `TenantUnitOfWork` using the least-privilege `app_runtime` (`NOBYPASSRLS`) role provisioned via [`backend/scripts/provision_neon_runtime_role.sql`](backend/scripts/provision_neon_runtime_role.sql).

### 2. Backend Installation & Run (`Python >= 3.12`)
```bash
cd backend
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# Linux / macOS:      source .venv/bin/activate
pip install -e ".[dev]"

# Compile or apply PostgreSQL 16 schemas, triggers, and RLS policies
alembic upgrade head --sql
# alembic upgrade head   # Run against a live PostgreSQL 16 instance via DIRECT_DB_URL

# Start API server
uvicorn src.main:app --reload --port 8000
```

### 3. Frontend PWA Installation & Run (`Node.js >= 20`)
```bash
cd frontend
npm install
npm run dev
```

### 4. Mandatory Quality & Architecture Gates
Every change is verified against static typing, hexagonal import contracts, unit/HTTP contract suites, offline DDL compilation, and strict PWA builds:

```bash
# Backend checks (working directory: backend/)
ruff check src tests
mypy src
lint-imports
pytest
alembic upgrade head --sql
```

```bash
# Frontend checks (working directory: frontend/)
npx tsc --noEmit
npm run build
```

---

## Status, Scope & Non-Commercial Notice

- **Work in Progress / Academic Case Study:** **AgroSync** (`agrotech-b2b-core`) is an ongoing engineering case study focused on hexagonal architecture, multi-tenant PostgreSQL Row-Level Security, deterministic financial/biological domain modeling, and `$0 COP` cloud deployment trade-offs. Current implementation covers the complete backend bounded contexts (`identity`, `production`, `inventory`, `finance`), database DDL/RLS infrastructure, automated test suites, and the foundational React/Vite PWA shell; interactive frontend domain workflows remain under active development.
- **No Commercial Affiliation or Proprietary Claim:** This repository does **not** represent commercial intellectual property, a registered company, or a production financial/accounting service. All domain scenarios, tax identifier formats (`NIT`), and municipality codes (`DANE`) are used solely for realistic technical modeling in an academic context.
