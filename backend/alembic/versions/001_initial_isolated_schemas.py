from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "001_initial_isolated_schemas"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TENANT_TABLES: tuple[tuple[str, str], ...] = (
    ("production", "farms"),
    ("production", "production_lots"),
    ("production", "livestock_events"),
    ("inventory", "inventory_items"),
    ("inventory", "inventory_movements"),
    ("finance", "lot_expenses"),
    ("finance", "capex_assets"),
    ("shared_outbox", "outbox_events"),
    ("shared_outbox", "outbox_deliveries"),
)

APPEND_ONLY_TABLES: tuple[tuple[str, str], ...] = (
    ("production", "livestock_events"),
    ("inventory", "inventory_movements"),
    ("shared_outbox", "outbox_events"),
    ("shared_outbox", "outbox_deliveries"),
)


def upgrade() -> None:
    for schema_name in ("identity", "production", "inventory", "finance", "shared_outbox"):
        op.execute(f"CREATE SCHEMA IF NOT EXISTS {schema_name}")

    op.execute(
        """
        CREATE OR REPLACE FUNCTION shared_outbox.current_org_id()
        RETURNS UUID
        LANGUAGE SQL
        STABLE
        AS $$
            SELECT NULLIF(current_setting('app.current_organization_id', TRUE), '')::UUID;
        $$
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION shared_outbox.prevent_ledger_mutation()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'Append-only ledger %.% prohibits % operations',
                TG_TABLE_SCHEMA,
                TG_TABLE_NAME,
                TG_OP;
        END;
        $$
        """
    )

    op.execute(
        "CREATE TYPE identity.member_role_enum AS ENUM ('OWNER', 'MANAGER', 'OPERATOR')"
    )
    op.execute(
        "CREATE TYPE production.sector_type_enum AS ENUM "
        "('LIVESTOCK_BOVINE', 'AQUACULTURE', 'CROP')"
    )
    op.execute(
        "CREATE TYPE production.lot_type_enum AS ENUM ('BREEDING', 'FATTENING')"
    )
    op.execute(
        "CREATE TYPE production.lot_status_enum AS ENUM ('ACTIVE', 'CLOSED')"
    )
    op.execute(
        "CREATE TYPE production.market_lock_status_enum AS ENUM "
        "('UNLOCKED', 'RESERVED', 'LOCKED')"
    )
    op.execute(
        "CREATE TYPE production.livestock_event_type_enum AS ENUM "
        "('PURCHASE', 'BIRTH', 'WEANING', 'INTERNAL_TRANSFER_OUT', "
        "'INTERNAL_TRANSFER_IN', 'WEIGHING', 'DEATH', 'SALE', 'CULL_SALE')"
    )
    op.execute(
        "CREATE TYPE inventory.inventory_movement_type_enum AS ENUM "
        "('PURCHASE', 'CONSUMPTION', 'ADJUSTMENT')"
    )
    op.execute(
        "CREATE TYPE finance.expense_category_enum AS ENUM "
        "('FEED_MINERALS', 'VETERINARY', 'PASTURE_RENT', 'LABOR', "
        "'TRANSPORT', 'UTILITIES', 'INVENTORY_CONSUMPTION', 'OTHER')"
    )
    op.execute(
        "CREATE TYPE finance.capex_allocation_method_enum AS ENUM "
        "('BY_HEAD_COUNT', 'EQUAL_PER_LOT')"
    )
    op.execute(
        "CREATE TYPE shared_outbox.delivery_status_enum AS ENUM ('PROCESSED', 'FAILED')"
    )

    op.create_table(
        "organizations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("legal_name", sa.String(length=200), nullable=False),
        sa.Column("tax_id_nit", sa.String(length=32), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("TRUE"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_organizations"),
        sa.UniqueConstraint("tax_id_nit", name="uq_organizations_tax_id_nit"),
        schema="identity",
    )

    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("full_name", sa.String(length=200), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("TRUE"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
        schema="identity",
    )

    op.create_table(
        "organization_members",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "member_role",
            postgresql.ENUM(
                "OWNER",
                "MANAGER",
                "OPERATOR",
                name="member_role_enum",
                schema="identity",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["identity.organizations.id"],
            name="fk_organization_members_organization_id",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["identity.users.id"],
            name="fk_organization_members_user_id",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_organization_members"),
        sa.UniqueConstraint(
            "organization_id",
            "user_id",
            name="uq_organization_members_org_user",
        ),
        schema="identity",
    )

    op.create_table(
        "farms",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "sector_type",
            postgresql.ENUM(
                "LIVESTOCK_BOVINE",
                "AQUACULTURE",
                "CROP",
                name="sector_type_enum",
                schema="production",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("dane_municipality_code", sa.String(length=16), nullable=False),
        sa.Column("total_area_hectares", sa.Numeric(14, 4), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("total_area_hectares >= 0", name="ck_farms_non_negative_area"),
        sa.PrimaryKeyConstraint("id", name="pk_farms"),
        schema="production",
    )

    op.create_table(
        "production_lots",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("farm_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column(
            "lot_type",
            postgresql.ENUM(
                "BREEDING",
                "FATTENING",
                name="lot_type_enum",
                schema="production",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            postgresql.ENUM(
                "ACTIVE",
                "CLOSED",
                name="lot_status_enum",
                schema="production",
                create_type=False,
            ),
            server_default=sa.text("'ACTIVE'"),
            nullable=False,
        ),
        sa.Column("current_head_count", sa.Integer(), nullable=False),
        sa.Column("available_quantity", sa.Integer(), nullable=False),
        sa.Column("committed_quantity", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "market_lock_status",
            postgresql.ENUM(
                "UNLOCKED",
                "RESERVED",
                "LOCKED",
                name="market_lock_status_enum",
                schema="production",
                create_type=False,
            ),
            server_default=sa.text("'UNLOCKED'"),
            nullable=False,
        ),
        sa.Column(
            "current_total_weight_kg",
            sa.Numeric(18, 4),
            server_default=sa.text("0.0000"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "opened_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "current_head_count >= 0 AND available_quantity >= 0 AND committed_quantity >= 0",
            name="ck_production_lots_non_negative_quantities",
        ),
        sa.CheckConstraint(
            "available_quantity + committed_quantity = current_head_count",
            name="ck_production_lots_quantity_conservation",
        ),
        sa.CheckConstraint(
            "current_total_weight_kg >= 0",
            name="ck_production_lots_non_negative_weight",
        ),
        sa.ForeignKeyConstraint(
            ["farm_id"],
            ["production.farms.id"],
            name="fk_production_lots_farm_id",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_production_lots"),
        sa.UniqueConstraint(
            "organization_id",
            "farm_id",
            "code",
            name="uq_production_lots_org_farm_code",
        ),
        schema="production",
    )

    op.create_table(
        "livestock_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("lot_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("client_event_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "event_type",
            postgresql.ENUM(
                "PURCHASE",
                "BIRTH",
                "WEANING",
                "INTERNAL_TRANSFER_OUT",
                "INTERNAL_TRANSFER_IN",
                "WEIGHING",
                "DEATH",
                "SALE",
                "CULL_SALE",
                name="livestock_event_type_enum",
                schema="production",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("head_delta", sa.Integer(), nullable=False),
        sa.Column("weight_kg", sa.Numeric(18, 4), nullable=True),
        sa.Column("unit_cost_cop", sa.Numeric(18, 4), nullable=True),
        sa.Column("related_lot_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["lot_id"],
            ["production.production_lots.id"],
            name="fk_livestock_events_lot_id",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_livestock_events"),
        sa.UniqueConstraint(
            "organization_id",
            "client_event_id",
            name="uq_livestock_events_org_client_event",
        ),
        schema="production",
    )

    op.create_table(
        "inventory_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sku", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("unit_of_measure", sa.String(length=32), nullable=False),
        sa.Column(
            "current_stock",
            sa.Numeric(18, 4),
            server_default=sa.text("0.0000"),
            nullable=False,
        ),
        sa.Column(
            "avg_unit_cost_cop",
            sa.Numeric(18, 4),
            server_default=sa.text("0.0000"),
            nullable=False,
        ),
        sa.Column(
            "min_stock_alert",
            sa.Numeric(18, 4),
            server_default=sa.text("0.0000"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "current_stock >= 0 AND avg_unit_cost_cop >= 0 AND min_stock_alert >= 0",
            name="ck_inventory_items_non_negative_balances",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_inventory_items"),
        sa.UniqueConstraint("organization_id", "sku", name="uq_inventory_items_org_sku"),
        schema="inventory",
    )

    op.create_table(
        "inventory_movements",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("client_event_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "movement_type",
            postgresql.ENUM(
                "PURCHASE",
                "CONSUMPTION",
                "ADJUSTMENT",
                name="inventory_movement_type_enum",
                schema="inventory",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("quantity_delta", sa.Numeric(18, 4), nullable=False),
        sa.Column("unit_cost_cop", sa.Numeric(18, 4), nullable=False),
        sa.Column("total_cost_cop", sa.Numeric(18, 4), nullable=False),
        sa.Column("target_lot_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "movement_type <> 'CONSUMPTION' OR target_lot_id IS NOT NULL",
            name="ck_inventory_movements_consumption_target_lot",
        ),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["inventory.inventory_items.id"],
            name="fk_inventory_movements_item_id",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_inventory_movements"),
        sa.UniqueConstraint(
            "organization_id",
            "client_event_id",
            name="uq_inventory_movements_org_client_event",
        ),
        schema="inventory",
    )

    op.create_table(
        "lot_expenses",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("lot_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("client_event_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_event_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "category",
            postgresql.ENUM(
                "FEED_MINERALS",
                "VETERINARY",
                "PASTURE_RENT",
                "LABOR",
                "TRANSPORT",
                "UTILITIES",
                "INVENTORY_CONSUMPTION",
                "OTHER",
                name="expense_category_enum",
                schema="finance",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("amount_cop", sa.Numeric(18, 4), nullable=False),
        sa.Column("labor_hours", sa.Numeric(10, 4), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("incurred_on", sa.Date(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "labor_hours IS NULL OR labor_hours >= 0",
            name="ck_lot_expenses_non_negative_labor_hours",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_lot_expenses"),
        sa.UniqueConstraint(
            "organization_id",
            "client_event_id",
            name="uq_lot_expenses_org_client_event",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "source_event_id",
            name="uq_lot_expenses_org_source_event",
        ),
        schema="finance",
    )

    op.create_table(
        "capex_assets",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("initial_cost_cop", sa.Numeric(18, 4), nullable=False),
        sa.Column("useful_life_months", sa.Integer(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column(
            "allocation_method",
            postgresql.ENUM(
                "BY_HEAD_COUNT",
                "EQUAL_PER_LOT",
                name="capex_allocation_method_enum",
                schema="finance",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("target_lot_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("initial_cost_cop >= 0", name="ck_capex_assets_non_negative_cost"),
        sa.CheckConstraint("useful_life_months > 0", name="ck_capex_assets_positive_life"),
        sa.PrimaryKeyConstraint("id", name="pk_capex_assets"),
        schema="finance",
    )

    op.create_table(
        "outbox_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(length=120), nullable=False),
        sa.Column("aggregate_type", sa.String(length=120), nullable=False),
        sa.Column("aggregate_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_outbox_events"),
        schema="shared_outbox",
    )

    op.create_table(
        "outbox_deliveries",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("consumer_name", sa.String(length=120), nullable=False),
        sa.Column(
            "status",
            postgresql.ENUM(
                "PROCESSED",
                "FAILED",
                name="delivery_status_enum",
                schema="shared_outbox",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "processed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["shared_outbox.outbox_events.id"],
            name="fk_outbox_deliveries_event_id",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_outbox_deliveries"),
        schema="shared_outbox",
    )

    op.create_index(
        "ix_outbox_deliveries_processed_once",
        "outbox_deliveries",
        ["event_id", "consumer_name"],
        unique=True,
        schema="shared_outbox",
        postgresql_where=sa.text("status = 'PROCESSED'"),
    )

    for schema_name, table_name in APPEND_ONLY_TABLES:
        op.execute(
            f"""
            CREATE TRIGGER trg_{table_name}_prevent_mutation
            BEFORE UPDATE OR DELETE ON {schema_name}.{table_name}
            FOR EACH ROW
            EXECUTE FUNCTION shared_outbox.prevent_ledger_mutation();
            """
        )

    for schema_name, table_name in TENANT_TABLES:
        op.execute(f"ALTER TABLE {schema_name}.{table_name} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {schema_name}.{table_name} FORCE ROW LEVEL SECURITY;")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation_policy ON {schema_name}.{table_name}
            USING (organization_id = shared_outbox.current_org_id())
            WITH CHECK (organization_id = shared_outbox.current_org_id());
            """
        )


def downgrade() -> None:
    for schema_name, table_name in reversed(TENANT_TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation_policy ON {schema_name}.{table_name};")
        op.execute(f"ALTER TABLE {schema_name}.{table_name} NO FORCE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {schema_name}.{table_name} DISABLE ROW LEVEL SECURITY;")

    for schema_name, table_name in reversed(APPEND_ONLY_TABLES):
        op.execute(
            f"DROP TRIGGER IF EXISTS trg_{table_name}_prevent_mutation "
            f"ON {schema_name}.{table_name};"
        )

    op.drop_index(
        "ix_outbox_deliveries_processed_once",
        table_name="outbox_deliveries",
        schema="shared_outbox",
    )
    op.drop_table("outbox_deliveries", schema="shared_outbox")
    op.drop_table("outbox_events", schema="shared_outbox")
    op.drop_table("capex_assets", schema="finance")
    op.drop_table("lot_expenses", schema="finance")
    op.drop_table("inventory_movements", schema="inventory")
    op.drop_table("inventory_items", schema="inventory")
    op.drop_table("livestock_events", schema="production")
    op.drop_table("production_lots", schema="production")
    op.drop_table("farms", schema="production")
    op.drop_table("organization_members", schema="identity")
    op.drop_table("users", schema="identity")
    op.drop_table("organizations", schema="identity")

    op.execute("DROP TYPE IF EXISTS shared_outbox.delivery_status_enum")
    op.execute("DROP TYPE IF EXISTS finance.capex_allocation_method_enum")
    op.execute("DROP TYPE IF EXISTS finance.expense_category_enum")
    op.execute("DROP TYPE IF EXISTS inventory.inventory_movement_type_enum")
    op.execute("DROP TYPE IF EXISTS production.livestock_event_type_enum")
    op.execute("DROP TYPE IF EXISTS production.market_lock_status_enum")
    op.execute("DROP TYPE IF EXISTS production.lot_status_enum")
    op.execute("DROP TYPE IF EXISTS production.lot_type_enum")
    op.execute("DROP TYPE IF EXISTS production.sector_type_enum")
    op.execute("DROP TYPE IF EXISTS identity.member_role_enum")

    op.execute("DROP FUNCTION IF EXISTS shared_outbox.prevent_ledger_mutation()")
    op.execute("DROP FUNCTION IF EXISTS shared_outbox.current_org_id()")

    for schema_name in ("shared_outbox", "finance", "inventory", "production", "identity"):
        op.execute(f"DROP SCHEMA IF EXISTS {schema_name}")
