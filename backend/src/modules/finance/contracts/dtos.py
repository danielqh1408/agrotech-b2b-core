from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from src.modules.finance.domain.enums import (
    CapexAllocationMethod,
    ExpenseCategory,
    FinancialLotType,
    MarginSimulationBasis,
)
from src.shared.kernel.value_objects import MoneyCOP, WeightKg


@dataclass(frozen=True, slots=True)
class LotCostSummaryDTO:
    organization_id: UUID
    lot_id: UUID
    direct_expenses: MoneyCOP
    allocated_capex: MoneyCOP
    total_cumulative_cost: MoneyCOP


@dataclass(frozen=True, slots=True)
class LotExpenseSnapshot:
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


@dataclass(frozen=True, slots=True)
class CapexAssetSnapshot:
    id: UUID
    organization_id: UUID
    name: str
    initial_cost_cop: MoneyCOP
    useful_life_months: int
    start_date: date
    allocation_method: CapexAllocationMethod
    target_lot_id: UUID | None
    daily_amortization_rate_cop: MoneyCOP
    amortization_end_date: date
    version: int
    created_at: datetime
    is_active: bool


@dataclass(frozen=True, slots=True)
class LotFinancialSummarySnapshot:
    organization_id: UUID
    lot_id: UUID
    lot_code: str
    lot_type: FinancialLotType
    as_of_date: date
    current_head_count: int
    current_live_weight_kg: WeightKg
    target_sale_weight_kg: WeightKg | None
    acquisition_and_transfer_in_cost_cop: MoneyCOP
    direct_expenses_non_inventory_cop: MoneyCOP
    inventory_consumption_expenses_cop: MoneyCOP
    capex_amortization_cop: MoneyCOP
    total_cost_cop: MoneyCOP
    expenses_by_category_cop: dict[ExpenseCategory, MoneyCOP]
    total_labor_hours: Decimal
    partial_sales_revenue_cop: MoneyCOP
    cull_sales_revenue_cop: MoneyCOP
    net_cost_cop: MoneyCOP
    net_remaining_cost_cop: MoneyCOP
    realized_profit_cop: MoneyCOP
    current_break_even_per_kg_cop: Decimal | None
    projected_break_even_per_kg_cop: Decimal | None
    weaned_calves_count: int
    break_even_per_weaned_calf_cop: Decimal | None
    total_dead_heads: int
    direct_mortality_loss_cop: MoneyCOP
    hypothetical_break_even_without_deaths_cop: Decimal | None
    break_even_delta_due_to_mortality_cop: Decimal | None


@dataclass(frozen=True, slots=True)
class LotMarginSimulationSnapshot:
    organization_id: UUID
    lot_id: UUID
    lot_type: FinancialLotType
    as_of_date: date
    basis: MarginSimulationBasis
    simulated_unit_price_cop: MoneyCOP
    estimated_output_quantity: Decimal
    output_unit: str
    estimated_revenue_cop: MoneyCOP
    net_cost_cop: MoneyCOP
    estimated_profit_cop: MoneyCOP
    estimated_margin_pct: Decimal | None
    unit_break_even_cop: Decimal | None
