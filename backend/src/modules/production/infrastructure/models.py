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

from src.modules.production.domain.enums import (
    LivestockEventType,
    LotStatus,
    LotType,
    MarketLockStatus,
    SectorType,
)
from src.shared.database import Base


class FarmModel(Base):
    __tablename__ = "farms"
    __table_args__ = (
        CheckConstraint("total_area_hectares >= 0", name="ck_farms_non_negative_area"),
        {"schema": "production"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    sector_type: Mapped[SectorType] = mapped_column(
        PG_ENUM(SectorType, name="sector_type_enum", schema="production", create_type=False),
        nullable=False,
    )
    dane_municipality_code: Mapped[str] = mapped_column(String(16), nullable=False)
    total_area_hectares: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class ProductionLotModel(Base):
    __tablename__ = "production_lots"
    __table_args__ = (
        CheckConstraint(
            "current_head_count >= 0 AND available_quantity >= 0 AND committed_quantity >= 0",
            name="ck_production_lots_non_negative_quantities",
        ),
        CheckConstraint(
            "available_quantity + committed_quantity = current_head_count",
            name="ck_production_lots_quantity_conservation",
        ),
        CheckConstraint(
            "current_total_weight_kg >= 0",
            name="ck_production_lots_non_negative_weight",
        ),
        UniqueConstraint(
            "organization_id",
            "farm_id",
            "code",
            name="uq_production_lots_org_farm_code",
        ),
        {"schema": "production"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    farm_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production.farms.id", name="fk_production_lots_farm_id"),
        nullable=False,
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    lot_type: Mapped[LotType] = mapped_column(
        PG_ENUM(LotType, name="lot_type_enum", schema="production", create_type=False),
        nullable=False,
    )
    status: Mapped[LotStatus] = mapped_column(
        PG_ENUM(LotStatus, name="lot_status_enum", schema="production", create_type=False),
        server_default=text("'ACTIVE'"),
        nullable=False,
    )
    current_head_count: Mapped[int] = mapped_column(Integer, nullable=False)
    available_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    committed_quantity: Mapped[int] = mapped_column(
        Integer,
        server_default=text("0"),
        nullable=False,
    )
    market_lock_status: Mapped[MarketLockStatus] = mapped_column(
        PG_ENUM(
            MarketLockStatus,
            name="market_lock_status_enum",
            schema="production",
            create_type=False,
        ),
        server_default=text("'UNLOCKED'"),
        nullable=False,
    )
    current_total_weight_kg: Mapped[Decimal] = mapped_column(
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
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LivestockEventModel(Base):
    __tablename__ = "livestock_events"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "client_event_id",
            name="uq_livestock_events_org_client_event",
        ),
        {"schema": "production"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    lot_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("production.production_lots.id", name="fk_livestock_events_lot_id"),
        nullable=False,
    )
    client_event_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    event_type: Mapped[LivestockEventType] = mapped_column(
        PG_ENUM(
            LivestockEventType,
            name="livestock_event_type_enum",
            schema="production",
            create_type=False,
        ),
        nullable=False,
    )
    head_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    unit_cost_cop: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    related_lot_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
