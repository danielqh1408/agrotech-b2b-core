from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ENUM as PG_ENUM
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.modules.inventory.domain.enums import InventoryMovementType
from src.shared.database import Base


class InventoryItemModel(Base):
    __tablename__ = "inventory_items"
    __table_args__ = (
        CheckConstraint(
            "current_stock >= 0 AND avg_unit_cost_cop >= 0 AND min_stock_alert >= 0",
            name="ck_inventory_items_non_negative_balances",
        ),
        UniqueConstraint("organization_id", "sku", name="uq_inventory_items_org_sku"),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    sku: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    unit_of_measure: Mapped[str] = mapped_column(String(32), nullable=False)
    current_stock: Mapped[Decimal] = mapped_column(
        Numeric(18, 4),
        server_default=text("0.0000"),
        nullable=False,
    )
    avg_unit_cost_cop: Mapped[Decimal] = mapped_column(
        Numeric(18, 4),
        server_default=text("0.0000"),
        nullable=False,
    )
    min_stock_alert: Mapped[Decimal] = mapped_column(
        Numeric(18, 4),
        server_default=text("0.0000"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(
        Integer,
        default=1,
        server_default=text("1"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class InventoryMovementModel(Base):
    __tablename__ = "inventory_movements"
    __table_args__ = (
        CheckConstraint(
            "movement_type <> 'CONSUMPTION' OR target_lot_id IS NOT NULL",
            name="ck_inventory_movements_consumption_target_lot",
        ),
        UniqueConstraint(
            "organization_id",
            "client_event_id",
            name="uq_inventory_movements_org_client_event",
        ),
        {"schema": "inventory"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    item_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.inventory_items.id", name="fk_inventory_movements_item_id"),
        nullable=False,
    )
    client_event_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    movement_type: Mapped[InventoryMovementType] = mapped_column(
        PG_ENUM(
            InventoryMovementType,
            name="inventory_movement_type_enum",
            schema="inventory",
            create_type=False,
        ),
        nullable=False,
    )
    quantity_delta: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit_cost_cop: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    total_cost_cop: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    target_lot_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
