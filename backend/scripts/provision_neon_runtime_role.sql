DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_runtime') THEN
        CREATE ROLE app_runtime
            LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS
            PASSWORD 'CHANGE_ME_RUNTIME_PASSWORD';
    ELSE
        ALTER ROLE app_runtime
            LOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS;
    END IF;
END
$$;

REVOKE ALL ON SCHEMA public FROM app_runtime;

GRANT USAGE ON SCHEMA identity, production, inventory, finance, shared_outbox TO app_runtime;
GRANT EXECUTE ON FUNCTION shared_outbox.current_org_id() TO app_runtime;

GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE
    identity.organizations,
    identity.users,
    identity.organization_members,
    production.farms,
    production.production_lots,
    inventory.inventory_items,
    finance.lot_expenses,
    finance.capex_assets
TO app_runtime;

GRANT SELECT, INSERT ON TABLE
    production.livestock_events,
    inventory.inventory_movements,
    shared_outbox.outbox_events,
    shared_outbox.outbox_deliveries
TO app_runtime;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'marketplace_runtime') THEN
        CREATE ROLE marketplace_runtime
            NOLOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS;
    END IF;
END
$$;

REVOKE ALL ON SCHEMA finance FROM marketplace_runtime;
REVOKE ALL ON ALL TABLES IN SCHEMA finance FROM marketplace_runtime;
REVOKE ALL ON ALL TABLES IN SCHEMA shared_outbox FROM marketplace_runtime;
GRANT USAGE ON SCHEMA production, shared_outbox TO marketplace_runtime;
GRANT EXECUTE ON FUNCTION shared_outbox.current_org_id() TO marketplace_runtime;
GRANT SELECT, UPDATE (available_quantity, committed_quantity, market_lock_status, version)
    ON TABLE production.production_lots TO marketplace_runtime;
