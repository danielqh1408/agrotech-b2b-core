# System Architecture

## 1. Hexagonal Modular Monolith
The backend is structured as a single deployable FastAPI service composed of four isolated bounded contexts (`identity`, `production`, `inventory`, `finance`) and a minimal kernel/infrastructure layer (`backend/src/shared/`).

### Layering Rules per Module
1. `domain/`: Pure Python business types, enums, invariants, and domain ports (`ProductionVerticalPort`). Must never import frameworks (`fastapi`, `sqlalchemy`, `pydantic`, `asyncpg`, `src.shared.database`).
2. `application/`: Use-case orchestration ports and repository `Protocol` definitions. Coordinates `TenantUnitOfWork` and `OutboxWriter` without embedding SQL or HTTP details.
3. `infrastructure/`: SQLAlchemy 2.0 `Mapped[...]` ORM models scoped exclusively to the module's own PostgreSQL schema, plus repository adapters.
4. `contracts/`: Public immutable DTOs and domain event payload definitions exposed to sibling modules.
5. `presentation/`: FastAPI `APIRouter` boundary and request/response adapters.

Both module isolation (`module-boundary-isolation`) and pure domain rules (`domain-layer-purity`) are statically verified on every build via `backend/.importlinter`.

### SOLID, High Cohesion & Low Coupling Gates
- **SRP (Single Responsibility):** Each use case, domain service, repository adapter, and router handler has one clear reason to change. Mixed HTTP/SQL/domain logic and god services are prohibited.
- **OCP (Open/Closed):** New production verticals, valuation policies, or event consumers extend the system by implementing `Protocol` ports (e.g., `ProductionVerticalPort`, `EventRegistry` handlers) rather than modifying core branching logic.
- **LSP (Liskov Substitution):** Any concrete implementation of a domain or repository `Protocol` must satisfy all type contracts and domain invariants without surprising callers or weakening guarantees.
- **ISP (Interface Segregation):** Repository and domain `Protocol` ports stay narrow and capability-focused so consumers never depend on methods they do not call.
- **DIP (Dependency Inversion):** High-level `domain/` and `application/` code depends strictly on `Protocol` abstractions; `infrastructure/` and `presentation/` wire concrete implementations at the composition root.
- **High Cohesion & Low Coupling:** Group tightly related invariants inside small, focused modules and classes; cross-module collaboration happens exclusively through `contracts/` DTOs or `shared_outbox` domain events.

## 2. $0 COP Cloud Runtime Topology
- **Frontend:** Static React + Vite + Tailwind PWA (`frontend/`) hosted on Cloudflare Pages, using Workbox precaching for static shell assets only.
- **Backend:** FastAPI + Uvicorn (`backend/src/main.py`) running on Render Free Tier. `backend/pyproject.toml` is the single source of truth for Python dependencies; `backend/requirements.txt` contains a single `.` line so Render's default `pip install -r requirements.txt` installs directly from `pyproject.toml` with zero version duplication.
- **Database:** Neon Serverless PostgreSQL 16 Free Tier with strict URL separation in `backend/src/shared/config.py`:
  - `POOLED_DB_URL`: Used by runtime `TenantUnitOfWork` via Neon PgBouncer transaction pooling with `asyncpg` `statement_cache_size=0` to prevent prepared statement collisions across pooled backend connections.
  - `DIRECT_DB_URL`: Used exclusively by `backend/alembic/env.py` for schema DDL migrations (`alembic upgrade head`).

## 3. Transactional Outbox & In-Process Pump
To keep infrastructure cost at $0 COP (no Kafka, RabbitMQ, or Celery worker processes) while preventing split-brain state across schemas:
1. Within a single `TenantUnitOfWork` transaction, the originating module writes its domain state and calls `OutboxWriter.stage(session, event)` (`backend/src/shared/outbox/writer.py`) to insert into `shared_outbox.outbox_events`.
2. After commit, HTTP handlers enqueue `InProcessOutboxPump.schedule_post_commit(background_tasks, organization_id)` via FastAPI `BackgroundTasks`.
3. `InProcessOutboxPump.drain_for_organization(organization_id)` (`backend/src/shared/outbox/pump.py`) executes each registered consumer inside a savepoint (`session.begin_nested()`) and appends an immutable `PROCESSED` or `FAILED` row to `shared_outbox.outbox_deliveries`. A partial unique index `(event_id, consumer_name) WHERE status = 'PROCESSED'` guarantees at-most-once effective processing per consumer.
4. Because Render Free instances sleep or restart, `backend/src/main.py` triggers `await outbox_pump.drain_on_startup()` inside FastAPI `lifespan` startup to drain any staged events left uncommitted to consumers before shutdown. If the database is unreachable at boot (for example during offline tests), startup drain safely returns `0`.

## 4. Frontend PWA Warmup & Idempotency Boundary
- On mount, `frontend/src/App.tsx` invokes `warmupBackendHealth()` (`frontend/src/api/warmup.ts`) against `GET /health` with an `AbortController` timeout to wake sleeping Render Free containers gracefully.
- All future write commands use `createMutationEnvelope()` (`frontend/src/api/client.ts`), generating a stable `client_event_id` (`crypto.randomUUID()`) that stays unchanged across client retries so backend `(organization_id, client_event_id)` unique constraints prevent duplicate ledger mutations.
- All UI strings are resolved through `frontend/src/i18n/index.ts` and `frontend/src/i18n/es-CO.ts`, keeping TypeScript API clients, identifiers, and backend models 100% English.
