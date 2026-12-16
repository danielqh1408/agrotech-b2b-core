from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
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

from src.modules.finance.domain.enums import CapexAllocationMethod, ExpenseCategory
from src.shared.database import Base


class LotExpenseModel(Base):
    __tablename__ = "lot_expenses"
    __table_args__ = (
        CheckConstraint(
            "labor_hours IS NULL OR labor_hours >= 0",
            name="ck_lot_expenses_non_negative_labor_hours",
        ),
        UniqueConstraint(
            "organization_id",
            "client_event_id",
            name="uq_lot_expenses_org_client_event",
        ),
        UniqueConstraint(
            "organization_id",
            "source_event_id",
            name="uq_lot_expenses_org_source_event",
        ),
        {"schema": "finance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    lot_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    client_event_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    source_event_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    category: Mapped[ExpenseCategory] = mapped_column(
        PG_ENUM(
            ExpenseCategory,
            name="expense_category_enum",
            schema="finance",
            create_type=False,
        ),
        nullable=False,
    )
    amount_cop: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    labor_hours: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    incurred_on: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class CapexAssetModel(Base):
    __tablename__ = "capex_assets"
    __table_args__ = (
        CheckConstraint(
            "initial_cost_cop >= 0",
            name="ck_capex_assets_non_negative_cost",
        ),
        CheckConstraint(
            "useful_life_months > 0",
            name="ck_capex_assets_positive_life",
        ),
        {"schema": "finance"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    initial_cost_cop: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    useful_life_months: Mapped[int] = mapped_column(Integer, nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    allocation_method: Mapped[CapexAllocationMethod] = mapped_column(
        PG_ENUM(
            CapexAllocationMethod,
            name="capex_allocation_method_enum",
            schema="finance",
            create_type=False,
        ),
        nullable=False,
    )
    target_lot_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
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
