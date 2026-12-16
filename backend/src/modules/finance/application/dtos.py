from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from src.modules.finance.contracts.dtos import CapexAssetSnapshot, LotExpenseSnapshot
from src.modules.finance.domain.entities import CapexAsset, LotExpense
from src.modules.finance.domain.enums import (
    CapexAllocationMethod,
    ExpenseCategory,
    MarginSimulationBasis,
)
from src.shared.kernel.value_objects import MoneyCOP, WeightKg


@dataclass(frozen=True, slots=True)
class RecordLotExpenseCommand:
    lot_id: UUID
    client_event_id: UUID
    category: ExpenseCategory
    amount_cop: MoneyCOP
    labor_hours: Decimal | int | str | None
    description: str
    incurred_on: date


@dataclass(frozen=True, slots=True)
class RecordLotExpenseResult:
    expense: LotExpenseSnapshot
    idempotent_replay: bool


@dataclass(frozen=True, slots=True)
class ListLotExpensesQuery:
    lot_id: UUID
    category: ExpenseCategory | None = None
    from_date: date | None = None
    to_date: date | None = None


@dataclass(frozen=True, slots=True)
class CreateCapexAssetCommand:
    name: str
    initial_cost_cop: MoneyCOP
    useful_life_months: int
    start_date: date
    allocation_method: CapexAllocationMethod
    target_lot_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class ListCapexAssetsQuery:
    target_lot_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class DeactivateCapexAssetCommand:
    asset_id: UUID
    expected_version: int | None = None


@dataclass(frozen=True, slots=True)
class GetLotFinancialSummaryQuery:
    lot_id: UUID
    as_of_date: date | None = None
    target_sale_weight_kg: WeightKg | None = None


@dataclass(frozen=True, slots=True)
class SimulateLotSaleMarginCommand:
    lot_id: UUID
    simulated_unit_price_cop: MoneyCOP
    basis: MarginSimulationBasis = MarginSimulationBasis.CURRENT
    as_of_date: date | None = None
    target_sale_weight_kg: WeightKg | None = None


@dataclass(frozen=True, slots=True)
class InventoryConsumedHandlingResult:
    expense: LotExpenseSnapshot
    idempotent_replay: bool


def to_expense_snapshot(expense: LotExpense) -> LotExpenseSnapshot:
    return LotExpenseSnapshot(
        id=expense.id,
        organization_id=expense.organization_id,
        lot_id=expense.lot_id,
        client_event_id=expense.client_event_id,
        source_event_id=expense.source_event_id,
        category=expense.category,
        amount_cop=expense.amount_cop,
        labor_hours=expense.labor_hours,
        description=expense.description,
        incurred_on=expense.incurred_on,
        created_at=expense.created_at,
    )


def to_capex_asset_snapshot(asset: CapexAsset) -> CapexAssetSnapshot:
    return CapexAssetSnapshot(
        id=asset.id,
        organization_id=asset.organization_id,
        name=asset.name,
        initial_cost_cop=asset.initial_cost_cop,
        useful_life_months=asset.useful_life_months,
        start_date=asset.start_date,
        allocation_method=asset.allocation_method,
        target_lot_id=asset.target_lot_id,
        daily_amortization_rate_cop=asset.daily_amortization_rate,
        amortization_end_date=asset.amortization_end_date,
        version=asset.version,
        created_at=asset.created_at,
        is_active=asset.is_active,
    )
