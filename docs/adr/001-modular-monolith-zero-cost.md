# ADR 001: Hexagonal Modular Monolith on $0 COP Cloud Tiers

- **Status:** Accepted
- **Date:** 2026-12-15

## Context
AgroTech B2B Core serves Colombian livestock and agricultural producers requiring strict financial traceability (COP `Decimal` accounting, CPP inventory valuation, CAPEX amortization, Breeding/Fattening break-even) and strict multi-tenant data isolation while operating on a $0 COP infrastructure budget:
- Frontend static hosting: Cloudflare Pages (Free Tier)
- Backend API runtime: Render Web Service (Free Tier, single container, sleeps on inactivity)
- Database: Neon Serverless PostgreSQL 16 (Free Tier, PgBouncer pooling)

Deploying distributed microservices, Kafka/RabbitMQ brokers, or dedicated Celery worker containers would violate the $0 COP constraint and introduce operational failure modes without business justification at initial tenant scale.

## Decision
1. **Single Deployable Modular Monolith:** Run `identity`, `production`, `inventory`, and `finance` inside one FastAPI process (`backend/src/main.py`) with strict hexagonal boundaries enforced statically by `backend/.importlinter`.
2. **Database Schema-Per-Module Isolation:** Isolate tables across 5 PostgreSQL schemas (`identity`, `production`, `inventory`, `finance`, `shared_outbox`) with zero cross-schema foreign keys or JOINs and mandatory fail-closed RLS (`TenantUnitOfWork`).
3. **In-Process Transactional Outbox:** Replace external message brokers with `shared_outbox.outbox_events` + `shared_outbox.outbox_deliveries`, drained post-commit via FastAPI `BackgroundTasks` and on container boot via `lifespan` (`InProcessOutboxPump.drain_on_startup()`).
4. **Cloudflare + Render Cold-Start Mitigation:** The React PWA (`frontend/`) probes `GET /health` on mount via `warmupBackendHealth()` and preserves client-generated `client_event_id` UUIDs across retries.

## Consequences
### Positive
- $0 COP monthly infrastructure cost across frontend, API, and PostgreSQL 16.
- Zero distributed transaction complexity while preserving module decoupling needed for future extraction.
- Deterministic offline DDL verification (`alembic upgrade head --sql`) and sub-second local unit testing.

### Trade-offs & Quantitative Extraction Triggers
- In-process outbox delivery pauses while a Render Free container sleeps and resumes on the next request or `lifespan` startup.
- Extract a bounded context or move the outbox pump to an external worker only when any of the following thresholds is sustained:
  1. Render Free memory usage exceeds `400 MB` RSS or outbox backlog exceeds `500` pending events at startup.
  2. P95 write API latency exceeds `800 ms` due to synchronous request load competing with `BackgroundTasks` outbox consumers.
  3. An external B2B Marketplace service requires independent scaling or dedicated network isolation from `finance`.
