# AgroTech B2B Core — Agent Governance Contract

## 1. Mandatory Reading Order
Every agent operating in this repository MUST read in the exact order below before inspecting or editing any code:
1. `AGENTS.md` (this contract).
2. `docs/MODULE_INDEX.md` (single-hop lookup to locate the exact bounded context, schema, contract, and file paths).
3. Load **only** the targeted document(s) required for the current task:
   - System topology, outbox lifecycle, or runtime wiring -> `docs/ARCHITECTURE.md`
   - Financial, biological, CAPEX, or pre-auction math & invariants -> `docs/DOMAIN_INVARIANTS.md`
   - PostgreSQL 16 schemas, RLS, append-only triggers, or Neon role grants -> `docs/DATABASE_AND_RLS.md`
   - Modular-monolith & $0 COP hosting rationale -> `docs/adr/001-modular-monolith-zero-cost.md`

Do NOT perform exploratory directory walks or read unrelated modules before checking `docs/MODULE_INDEX.md`.

## 2. Hard Architectural Laws
1. **Strict Hexagonal Bounded Contexts:** Business domains live exclusively under `backend/src/modules/` (`identity`, `production`, `inventory`, `finance`). Every module exposes `domain/`, `application/`, `infrastructure/`, `contracts/`, and `presentation/`.
2. **Enforced Module Boundaries (`.importlinter`):**
   - Cross-module imports are permitted **only** through `src.modules.<module>.contracts` or `src.shared`.
   - `domain/` layers MUST remain pure Python (`decimal`, `dataclasses`, `enum`, `typing`, `uuid`, `datetime`, and `src.shared.kernel`) and are forbidden from importing `fastapi`, `sqlalchemy`, `pydantic`, `asyncpg`, or `src.shared.database`.
3. **Zero Cross-Schema Foreign Keys or JOINs:** PostgreSQL isolates `identity`, `production`, `inventory`, `finance`, and `shared_outbox`. External entity references across schemas use plain `UUID` columns without foreign keys and synchronize asynchronously via the transactional outbox or module `contracts/`.
4. **Deterministic Financial & Biological Arithmetic:** All monetary, weight, and quantity calculations MUST use `decimal.Decimal` (`ROUND_HALF_UP`, 4 internal decimal places, 2 COP total decimal places) through `MoneyCOP`, `WeightKg`, and `Quantity` in `backend/src/shared/kernel/value_objects.py`. Binary `float` inputs are strictly rejected with `TypeError`.
5. **Fail-Closed Row-Level Security & Pooled Runtime:**
   - Every tenant-scoped table in `production`, `inventory`, `finance`, and `shared_outbox` enforces `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` using `shared_outbox.current_org_id()`.
   - Runtime database access MUST go through `TenantUnitOfWork` in `backend/src/shared/database.py`, which issues transaction-scoped `SET LOCAL app.current_organization_id` (never session-level `SET`) over `POOLED_DB_URL` with `statement_cache_size=0`.
   - `DIRECT_DB_URL` is reserved exclusively for Alembic migrations (`backend/alembic/env.py`).
6. **Append-Only Ledgers & Client Idempotency:** `production.livestock_events`, `inventory.inventory_movements`, `shared_outbox.outbox_events`, and `shared_outbox.outbox_deliveries` are immutable ledgers protected by `shared_outbox.prevent_ledger_mutation()` triggers. Write operations carry `client_event_id` for `(organization_id, client_event_id)` deduplication.
7. **Language & Zero-Comment Code Standard:**
   - 100% English in all SQL, Python, and TypeScript identifiers, schemas, ENUMs, DTOs, and i18n keys.
   - Colombian Spanish (`es-CO`) copy is isolated exclusively inside `frontend/src/i18n/es-CO.ts`.
   - **Zero inline comments and zero docstrings** in `.py`, `.ts`, `.tsx`, and `.sql` files. All rationale, formulas, and operational rules live in `AGENTS.md` and `docs/`.
8. **SOLID, High Cohesion & Low Coupling Gates:**
   - **SOLID Principles:** Every class, use case, and module MUST adhere to Single Responsibility (SRP), Open/Closed (OCP — extend behavior via domain `Protocol` implementations such as `ProductionVerticalPort`, not conditional branching), Liskov Substitution (LSP — all protocol implementations honor domain invariants and return types without weakening postconditions), Interface Segregation (ISP — small, focused `Protocol` ports per capability), and Dependency Inversion (DIP — `application/` and `domain/` depend solely on `Protocol` abstractions, never concrete ORM/HTTP adapters).
   - **High Cohesion:** Keep classes, services, and use cases small and single-purpose. God services, mega-repositories, and mixed transport/persistence/domain responsibilities are strictly forbidden.
   - **Low Coupling:** Depend strictly on domain/application `Protocol` abstractions within a module, and communicate across bounded contexts exclusively via `src.modules.<module>.contracts` DTOs or asynchronous `shared_outbox` domain events.

## 3. Minimal-Diff & Anti-Wandering Discipline
- Navigate directly to target files using `docs/MODULE_INDEX.md`.
- Edit strictly within the files and modules requested by the user task.
- Forbid modifying unrelated modules, adding unrequested CRUD endpoints, inventing abstractions, or performing opportunistic cleanups outside task scope.
- Never commit `.env`, virtual environments, `node_modules`, or build artifacts (enforced by `.gitignore` and `.env.example`).

## 4. Mandatory Verification Commands
Run all applicable checks in the foreground before concluding any change:

### Backend (working directory: `backend/`)
- Lint: `ruff check src tests`
- Strict static typing: `mypy src`
- Hexagonal boundary contracts: `lint-imports`
- Unit tests: `pytest`
- Offline DDL compilation check: `alembic upgrade head --sql`

### Frontend (working directory: `frontend/`)
- TypeScript strict check: `npx tsc --noEmit`
- Production PWA build: `npm run build`

## 5. Living Changelog Rules & History
Whenever any change adds, removes, or alters a bounded context, public `contracts/` DTO/event, database table/column/policy, domain invariant, or verification command, update `docs/MODULE_INDEX.md`, the relevant `docs/*.md` file, and append a dated entry below in the same commit/turn.

### Changelog
- **2026-12-16:** Implemented the complete `finance` hexagonal bounded context (Slice 4: `domain`, `application`, `infrastructure`, `contracts`, `presentation`), deterministic `Decimal` CAPEX linear amortization (`BY_HEAD_COUNT` & `EQUAL_PER_LOT`), Fattening/Breeding break-even calculators, chronological mortality economic loss, and margin simulator, 8 SRP use cases including idempotent `inventory.consumed.v1` outbox consumption with transaction-scoped `SET LOCAL` RLS safety (`SqlAlchemySessionFinanceUnitOfWork`), public `FinanceQueryPort` / summary contracts, `/api/v1/finance/*` RBAC-protected routes, `backend/src/main.py` composition root and outbox consumer wiring, and domain/adapter/use-case/HTTP contract test suites.
- **2026-12-15:** Implemented the complete `inventory` hexagonal bounded context (Slice 3: `domain`, `application`, `infrastructure`, `contracts`, `presentation`), deterministic `Decimal` Weighted Moving Average Cost (CPP) calculator (`4` internal decimal places, `2` COP total decimal places), `InventoryItem` & append-only `InventoryMovement` entities with row-level `FOR UPDATE` + optimistic `version` locking and `client_event_id` idempotency, `InventoryConsumedV1` (`inventory.consumed.v1`) atomic transactional outbox staging, public `InventoryQueryPort` / snapshot contracts, `/api/v1/inventory/items*` RBAC-protected routes with `ProductionQueryPort` active-lot validation and `BackgroundTasks` `InProcessOutboxPump` trigger, `backend/src/main.py` composition root wiring, and unit/HTTP contract test suites.
- **2026-12-15:** Implemented the complete `production` hexagonal bounded context (Slice 2: `domain`, `application`, `infrastructure`, `contracts`, `presentation`), OCP `VerticalRegistry` with `BovineBreedingStrategy` and `BovineFatteningStrategy`, 10 SRP use cases including atomic dual-lot `BREEDING -> FATTENING` transfers with deterministic ascending UUID locking and UUIDv5 idempotency, pre-auction offer reservation invariants, public `ProductionQueryPort` / `LivestockEventRecordedV1` / `LotTransferredV1` contracts, `/api/v1/{farms,lots}` RBAC-protected routes with `BackgroundTasks` `InProcessOutboxPump` trigger, `backend/src/main.py` composition root wiring, and unit/HTTP contract test suites.
- **2026-12-15:** Implemented the complete `identity` hexagonal bounded context (`domain`, `application`, `infrastructure`, `contracts`, `presentation`), Argon2id (`argon2-cffi`) and PyJWT adapters, public contracts (`TenantActor`, `ActorRole`, `get_current_actor`, `require_roles`, `get_tenant_uow`), `/api/v1/auth/{register,login,refresh,logout,me}` endpoints, JWT/cookie settings in `backend/src/shared/config.py` and `.env.example`, composition root wiring in `backend/src/main.py`, and unit/HTTP contract test suites.
- **2026-12-15:** Resolved audit blockers: aligned `OutboxDeliveryModel.status` and `InProcessOutboxPump` to `DeliveryStatus` (`shared_outbox.delivery_status_enum`, `create_type=False`), hardened `Settings.cors_allowed_origins` with `NoDecode` JSON/CSV parsing and unit tests (`backend/tests/unit/test_config_cors.py`), updated `.env.example` to JSON array syntax, granted `USAGE ON SCHEMA shared_outbox` and `EXECUTE ON FUNCTION shared_outbox.current_org_id()` (with zero table privileges in `shared_outbox` and `finance`) to `marketplace_runtime` in `backend/scripts/provision_neon_runtime_role.sql` and `docs/DATABASE_AND_RLS.md`, added 1-line `backend/requirements.txt` (`.`) for Render Free, and codified SOLID / high-cohesion / low-coupling gates in `AGENTS.md` and `docs/ARCHITECTURE.md`.
- **2026-12-15:** Initialized repository governance, 5-schema PostgreSQL 16 Alembic migration (`backend/alembic/versions/001_initial_isolated_schemas.py`), hexagonal backend scaffold (`identity`, `production`, `inventory`, `finance`, `shared`), `ProductionVerticalPort` extensible protocol, `shared/outbox` in-process pump, `backend/scripts/provision_neon_runtime_role.sql`, and React/Vite/Tailwind `es-CO` PWA scaffold (`frontend/`).
