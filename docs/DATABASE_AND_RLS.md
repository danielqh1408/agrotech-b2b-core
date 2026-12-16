# Database Schema Isolation, RLS & Neon Role Provisioning

## 1. Five Isolated PostgreSQL 16 Schemas
Defined in `backend/alembic/versions/001_initial_isolated_schemas.py`:
1. `identity`: `organizations`, `users`, `organization_members` (`member_role_enum`: `OWNER`, `MANAGER`, `OPERATOR`).
2. `production`: `farms` (`sector_type_enum`, `dane_municipality_code`), `production_lots`, `livestock_events`.
3. `inventory`: `inventory_items`, `inventory_movements`.
4. `finance`: `lot_expenses`, `capex_assets`.
5. `shared_outbox`: `outbox_events`, `outbox_deliveries`.

**Cross-Schema Isolation Rule:** Foreign keys are allowed **only within the same schema** (for example, `production.production_lots.farm_id -> production.farms.id`). Cross-schema entity links (`lot_expenses.lot_id`, `inventory_movements.target_lot_id`, `capex_assets.target_lot_id`, `*.organization_id`) are plain `UUID` columns with zero cross-schema foreign keys and zero cross-schema JOINs.

## 2. Fail-Closed Row-Level Security (RLS)
Migration `001` defines:
```sql
CREATE OR REPLACE FUNCTION shared_outbox.current_org_id()
RETURNS UUID
LANGUAGE SQL
STABLE
AS $$
    SELECT NULLIF(current_setting('app.current_organization_id', TRUE), '')::UUID;
$$
```
- If `app.current_organization_id` is unset or `''`, `NULLIF(..., '')` yields `NULL` instead of throwing an invalid UUID cast error.
- Because `organization_id = NULL` evaluates to `UNKNOWN` (falsy) in SQL predicates, RLS **fails closed (returns 0 rows and rejects writes)** whenever tenant context is missing.
- Both `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` plus `tenant_isolation_policy` (`USING` and `WITH CHECK` against `shared_outbox.current_org_id()`) are applied to all 9 tenant-scoped tables:
  - `production.farms`, `production.production_lots`, `production.livestock_events`
  - `inventory.inventory_items`, `inventory.inventory_movements`
  - `finance.lot_expenses`, `finance.capex_assets`
  - `shared_outbox.outbox_events`, `shared_outbox.outbox_deliveries`

## 3. Why `SET LOCAL` Is Mandatory with Neon PgBouncer (`backend/src/shared/database.py`)
- Runtime queries use `POOLED_DB_URL` (`backend/src/shared/config.py`) routed through Neon's PgBouncer in **transaction pooling** mode with `asyncpg` `statement_cache_size=0`.
- Session-level `SET app.current_organization_id` would leak tenant state across pooled connections or fail unpredictably when PgBouncer reassigns the backend server connection after a transaction ends.
- `TenantUnitOfWork` strictly validates `isinstance(organization_id, UUID)`, begins an explicit database transaction, and executes `SET LOCAL app.current_organization_id = '<uuid>'` so the setting is atomically scoped to that transaction only.

## 4. Append-Only Immutable Ledgers
`shared_outbox.prevent_ledger_mutation()` raises an exception on any `UPDATE` or `DELETE`. `BEFORE UPDATE OR DELETE` triggers attach this guard to:
1. `production.livestock_events`
2. `inventory.inventory_movements`
3. `shared_outbox.outbox_events`
4. `shared_outbox.outbox_deliveries`

## 5. Provisioning Least-Privilege Roles on Neon (`backend/scripts/provision_neon_runtime_role.sql`)
Neon's default database owner role (`neondb_owner`) has elevated privileges and owns tables. **Never run the FastAPI runtime as the schema owner.**

### Execution Steps
1. Run Alembic migrations offline check or online migration using `DIRECT_DB_URL` (`neondb_owner`):
   ```bash
   alembic upgrade head
   ```
2. Connect with `neondb_owner` to execute `backend/scripts/provision_neon_runtime_role.sql` (replace `'CHANGE_ME_RUNTIME_PASSWORD'` with a secret stored in Render environment variables).
3. Configure `POOLED_DB_URL` in Render using the `app_runtime` credentials against the Neon `-pooler` hostname.

### What `provision_neon_runtime_role.sql` Enforces
- `app_runtime`: Created with `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS`, guaranteeing RLS applies to every runtime query (`NOBYPASSRLS` + `FORCE ROW LEVEL SECURITY`). Grants `SELECT, INSERT, UPDATE, DELETE` on mutable tables and `SELECT, INSERT` only on the 4 append-only ledger tables.
- `marketplace_runtime`: Pre-provisioned least-privilege role (`NOBYPASSRLS`) with `REVOKE ALL ON SCHEMA finance`, `REVOKE ALL ON ALL TABLES IN SCHEMA finance`, and `REVOKE ALL ON ALL TABLES IN SCHEMA shared_outbox`. Grants `USAGE ON SCHEMA production, shared_outbox` and `EXECUTE ON FUNCTION shared_outbox.current_org_id()` solely so PostgreSQL can evaluate the `production.production_lots` RLS policy without `permission denied for schema shared_outbox`, while restricting table access strictly to `SELECT, UPDATE (available_quantity, committed_quantity, market_lock_status, version)` on `production.production_lots` and maintaining zero privileges on all `shared_outbox` and `finance` tables.
