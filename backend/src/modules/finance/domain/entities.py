from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from src.modules.finance.domain.enums import CapexAllocationMethod, ExpenseCategory
from src.modules.finance.domain.exceptions import (
    InvalidFinanceFieldError,
    ReservedExpenseCategoryError,
)
from src.modules.finance.domain.value_objects import (
    derive_inventory_consumption_client_event_id,
    normalize_asset_name,
    normalize_expense_description,
    parse_labor_hours,
    require_aware_datetime,
    require_non_negative_money,
    require_positive_int,
    require_positive_money,
)
from src.shared.kernel.value_objects import MoneyCOP


@dataclass(frozen=True, slots=True)
class LotExpense:
    id: UUID
    organization_id: UUID
    lot_id: UUID
    client_event_id: UUID
    source_event_id: UUID | None
    category: ExpenseCategory
    amount_cop: MoneyCOP
    labor_hours: Decimal | None
    description: str
    incurred_on: date
    created_at: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.category, ExpenseCategory):
            raise InvalidFinanceFieldError("Invalid expense category")
        require_non_negative_money(self.amount_cop, "amount_cop")
        object.__setattr__(
            self,
            "amount_cop",
            MoneyCOP.from_total(self.amount_cop.amount),
        )
        normalized_hours = parse_labor_hours(self.labor_hours)
        object.__setattr__(self, "labor_hours", normalized_hours)
        if self.category != ExpenseCategory.LABOR and normalized_hours is not None:
            raise InvalidFinanceFieldError(
                "labor_hours is only permitted for LABOR expenses"
            )
        if self.category == ExpenseCategory.INVENTORY_CONSUMPTION and self.source_event_id is None:
            raise InvalidFinanceFieldError(
                "INVENTORY_CONSUMPTION expenses require source_event_id"
            )
        if not isinstance(self.incurred_on, date) or isinstance(self.incurred_on, datetime):
            raise InvalidFinanceFieldError("incurred_on must be a date")
        object.__setattr__(
            self,
            "description",
            normalize_expense_description(self.description),
        )
        require_aware_datetime(self.created_at, "created_at")

    @classmethod
    def create_direct(
        cls,
        *,
        expense_id: UUID,
        organization_id: UUID,
        lot_id: UUID,
        client_event_id: UUID,
        category: ExpenseCategory,
        amount_cop: MoneyCOP,
        labor_hours: Decimal | int | str | None,
        description: str,
        incurred_on: date,
        created_at: datetime | None = None,
    ) -> "LotExpense":
        if not isinstance(category, ExpenseCategory):
            raise InvalidFinanceFieldError("Invalid expense category")
        if category == ExpenseCategory.INVENTORY_CONSUMPTION:
            raise ReservedExpenseCategoryError(
                "INVENTORY_CONSUMPTION is reserved exclusively for inventory outbox events"
            )
        normalized_amount = MoneyCOP.from_total(
            require_non_negative_money(amount_cop, "amount_cop").amount
        )
        normalized_hours = parse_labor_hours(labor_hours)
        if category == ExpenseCategory.LABOR:
            if normalized_amount.amount == Decimal("0.0000") and (
                normalized_hours is None or normalized_hours <= Decimal("0.0000")
            ):
                raise InvalidFinanceFieldError(
                    "Unpaid LABOR expense with amount_cop=0 requires positive labor_hours"
                )
        else:
            require_positive_money(normalized_amount, "amount_cop")
            if normalized_hours is not None:
                raise InvalidFinanceFieldError(
                    "labor_hours is only permitted for LABOR expenses"
                )
        return cls(
            id=expense_id,
            organization_id=organization_id,
            lot_id=lot_id,
            client_event_id=client_event_id,
            source_event_id=None,
            category=category,
            amount_cop=normalized_amount,
            labor_hours=normalized_hours,
            description=description,
            incurred_on=incurred_on,
            created_at=created_at or datetime.now(UTC),
        )

    @classmethod
    def create_from_inventory_consumption(
        cls,
        *,
        expense_id: UUID,
        organization_id: UUID,
        lot_id: UUID,
        source_event_id: UUID,
        amount_cop: MoneyCOP,
        description: str,
        incurred_on: date,
        created_at: datetime | None = None,
    ) -> "LotExpense":
        normalized_amount = MoneyCOP.from_total(
            require_non_negative_money(amount_cop, "amount_cop").amount
        )
        return cls(
            id=expense_id,
            organization_id=organization_id,
            lot_id=lot_id,
            client_event_id=derive_inventory_consumption_client_event_id(source_event_id),
            source_event_id=source_event_id,
            category=ExpenseCategory.INVENTORY_CONSUMPTION,
            amount_cop=normalized_amount,
            labor_hours=None,
            description=description,
            incurred_on=incurred_on,
            created_at=created_at or datetime.now(UTC),
        )


@dataclass(frozen=True, slots=True)
class CapexAsset:
    id: UUID
    organization_id: UUID
    name: str
    initial_cost_cop: MoneyCOP
    useful_life_months: int
    start_date: date
    allocation_method: CapexAllocationMethod
    target_lot_id: UUID | None
    version: int
    created_at: datetime
    is_active: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", normalize_asset_name(self.name))
        require_non_negative_money(self.initial_cost_cop, "initial_cost_cop")
        object.__setattr__(
            self,
            "initial_cost_cop",
            MoneyCOP.from_total(self.initial_cost_cop.amount),
        )
        require_positive_int(self.useful_life_months, "useful_life_months")
        if not isinstance(self.start_date, date) or isinstance(self.start_date, datetime):
            raise InvalidFinanceFieldError("start_date must be a date")
        if not isinstance(self.allocation_method, CapexAllocationMethod):
            raise InvalidFinanceFieldError("Invalid capex allocation_method")
        require_positive_int(self.version, "version")
        require_aware_datetime(self.created_at, "created_at")
        if not isinstance(self.is_active, bool):
            raise InvalidFinanceFieldError("is_active must be a bool")

    @property
    def useful_life_days(self) -> int:
        return self.useful_life_months * 30

    @property
    def daily_amortization_rate(self) -> MoneyCOP:
        return MoneyCOP(self.initial_cost_cop.amount).divide(self.useful_life_days)

    @property
    def amortization_end_date(self) -> date:
        return self.start_date + timedelta(days=self.useful_life_days - 1)

    @classmethod
    def create(
        cls,
        *,
        asset_id: UUID,
        organization_id: UUID,
        name: str,
        initial_cost_cop: MoneyCOP,
        useful_life_months: int,
        start_date: date,
        allocation_method: CapexAllocationMethod,
        target_lot_id: UUID | None = None,
        created_at: datetime | None = None,
    ) -> "CapexAsset":
        require_positive_money(initial_cost_cop, "initial_cost_cop")
        require_positive_int(useful_life_months, "useful_life_months")
        return cls(
            id=asset_id,
            organization_id=organization_id,
            name=name,
            initial_cost_cop=MoneyCOP.from_total(initial_cost_cop.amount),
            useful_life_months=useful_life_months,
            start_date=start_date,
            allocation_method=allocation_method,
            target_lot_id=target_lot_id,
            version=1,
            created_at=created_at or datetime.now(UTC),
            is_active=True,
        )

    def deactivate(self) -> "CapexAsset":
        return replace(self, is_active=False, version=self.version + 1)
