from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import ENUM as PG_ENUM
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.modules.inventory.domain.enums import InventoryMovementType
from src.shared.database import Base


class InventoryItemModel(Base):
    __tablename__ = "inventory_items"
    __table_args__ = {"schema": "inventory"}

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    sku: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    unit_of_measure: Mapped[str] = mapped_column(String(32), nullable=False)
    current_stock: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    avg_unit_cost_cop: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    min_stock_alert: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class InventoryMovementModel(Base):
    __tablename__ = "inventory_movements"
    __table_args__ = {"schema": "inventory"}

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    item_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.inventory_items.id"),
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
