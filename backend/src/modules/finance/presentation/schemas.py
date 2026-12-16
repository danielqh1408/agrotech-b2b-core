from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StrictInt

from src.modules.finance.contracts.dtos import (
    CapexAssetSnapshot,
    LotExpenseSnapshot,
    LotFinancialSummarySnapshot,
    LotMarginSimulationSnapshot,
)
from src.modules.finance.domain.enums import (
    CapexAllocationMethod,
    ExpenseCategory,
    FinancialLotType,
    MarginSimulationBasis,
)


def _reject_float_and_bool_decimal(value: Any) -> Decimal:
    if isinstance(value, (bool, float)):
        raise ValueError("Binary float and boolean inputs are forbidden; provide a string or int")
    if not isinstance(value, (Decimal, int, str)):
        raise ValueError("Expected a decimal string, integer, or Decimal")
    if isinstance(value, str) and not value.strip():
        raise ValueError("Decimal string must not be empty")
    try:
        parsed = value if isinstance(value, Decimal) else Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("Invalid decimal format") from exc
    if not parsed.is_finite():
        raise ValueError("Decimal value must be finite")
    return parsed


StrictDecimal = Annotated[Decimal, BeforeValidator(_reject_float_and_bool_decimal)]


class RecordLotExpenseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_event_id: UUID
    lot_id: UUID
    category: ExpenseCategory
    amount_cop: StrictDecimal = Field(ge=Decimal("0"))
    labor_hours: StrictDecimal | None = Field(default=None, ge=Decimal("0"))
    description: str = Field(min_length=1, max_length=2000)
    incurred_on: date


class LotExpenseResponse(BaseModel):
    id: UUID
    organization_id: UUID
    lot_id: UUID
    client_event_id: UUID
    source_event_id: UUID | None
    category: ExpenseCategory
    amount_cop: Decimal
    labor_hours: Decimal | None
    description: str
    incurred_on: date
    created_at: datetime

    @classmethod
    def from_snapshot(cls, snapshot: LotExpenseSnapshot) -> "LotExpenseResponse":
        return cls(
            id=snapshot.id,
            organization_id=snapshot.organization_id,
            lot_id=snapshot.lot_id,
            client_event_id=snapshot.client_event_id,
            source_event_id=snapshot.source_event_id,
            category=snapshot.category,
            amount_cop=snapshot.amount_cop.to_total_cop(),
            labor_hours=snapshot.labor_hours,
            description=snapshot.description,
            incurred_on=snapshot.incurred_on,
            created_at=snapshot.created_at,
        )


class RecordLotExpenseResponse(BaseModel):
    expense: LotExpenseResponse
    idempotent_replay: bool


class CreateCapexAssetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    initial_cost_cop: StrictDecimal = Field(gt=Decimal("0"))
    useful_life_months: StrictInt = Field(gt=0)
    start_date: date
    allocation_method: CapexAllocationMethod
    target_lot_id: UUID | None = None


class DeactivateCapexAssetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: StrictInt | None = Field(default=None, ge=1)


class CapexAssetResponse(BaseModel):
    id: UUID
    organization_id: UUID
    name: str
    initial_cost_cop: Decimal
    useful_life_months: int
    start_date: date
    allocation_method: CapexAllocationMethod
    target_lot_id: UUID | None
    daily_amortization_rate_cop: Decimal
    amortization_end_date: date
    version: int
    created_at: datetime
    is_active: bool

    @classmethod
    def from_snapshot(cls, snapshot: CapexAssetSnapshot) -> "CapexAssetResponse":
        return cls(
            id=snapshot.id,
            organization_id=snapshot.organization_id,
            name=snapshot.name,
            initial_cost_cop=snapshot.initial_cost_cop.to_total_cop(),
            useful_life_months=snapshot.useful_life_months,
            start_date=snapshot.start_date,
            allocation_method=snapshot.allocation_method,
            target_lot_id=snapshot.target_lot_id,
            daily_amortization_rate_cop=snapshot.daily_amortization_rate_cop.amount,
            amortization_end_date=snapshot.amortization_end_date,
            version=snapshot.version,
            created_at=snapshot.created_at,
            is_active=snapshot.is_active,
        )


class LotFinancialSummaryResponse(BaseModel):
    organization_id: UUID
    lot_id: UUID
    lot_code: str
    lot_type: FinancialLotType
    as_of_date: date
    current_head_count: int
    current_live_weight_kg: Decimal
    target_sale_weight_kg: Decimal | None
    acquisition_and_transfer_in_cost_cop: Decimal
    direct_expenses_non_inventory_cop: Decimal
    inventory_consumption_expenses_cop: Decimal
    capex_amortization_cop: Decimal
    total_cost_cop: Decimal
    expenses_by_category_cop: dict[ExpenseCategory, Decimal]
    total_labor_hours: Decimal
    partial_sales_revenue_cop: Decimal
    cull_sales_revenue_cop: Decimal
    net_cost_cop: Decimal
    net_remaining_cost_cop: Decimal
    realized_profit_cop: Decimal
    current_break_even_per_kg_cop: Decimal | None
    projected_break_even_per_kg_cop: Decimal | None
    weaned_calves_count: int
    break_even_per_weaned_calf_cop: Decimal | None
    total_dead_heads: int
    direct_mortality_loss_cop: Decimal
    hypothetical_break_even_without_deaths_cop: Decimal | None
    break_even_delta_due_to_mortality_cop: Decimal | None

    @classmethod
    def from_snapshot(
        cls,
        snapshot: LotFinancialSummarySnapshot,
    ) -> "LotFinancialSummaryResponse":
        return cls(
            organization_id=snapshot.organization_id,
            lot_id=snapshot.lot_id,
            lot_code=snapshot.lot_code,
            lot_type=snapshot.lot_type,
            as_of_date=snapshot.as_of_date,
            current_head_count=snapshot.current_head_count,
            current_live_weight_kg=snapshot.current_live_weight_kg.value,
            target_sale_weight_kg=(
                snapshot.target_sale_weight_kg.value
                if snapshot.target_sale_weight_kg is not None
                else None
            ),
            acquisition_and_transfer_in_cost_cop=(
                snapshot.acquisition_and_transfer_in_cost_cop.to_total_cop()
            ),
            direct_expenses_non_inventory_cop=(
                snapshot.direct_expenses_non_inventory_cop.to_total_cop()
            ),
            inventory_consumption_expenses_cop=(
                snapshot.inventory_consumption_expenses_cop.to_total_cop()
            ),
            capex_amortization_cop=snapshot.capex_amortization_cop.to_total_cop(),
            total_cost_cop=snapshot.total_cost_cop.to_total_cop(),
            expenses_by_category_cop={
                category: amount.to_total_cop()
                for category, amount in snapshot.expenses_by_category_cop.items()
            },
            total_labor_hours=snapshot.total_labor_hours,
            partial_sales_revenue_cop=snapshot.partial_sales_revenue_cop.to_total_cop(),
            cull_sales_revenue_cop=snapshot.cull_sales_revenue_cop.to_total_cop(),
            net_cost_cop=snapshot.net_cost_cop.to_total_cop(),
            net_remaining_cost_cop=snapshot.net_remaining_cost_cop.to_total_cop(),
            realized_profit_cop=snapshot.realized_profit_cop.to_total_cop(),
            current_break_even_per_kg_cop=snapshot.current_break_even_per_kg_cop,
            projected_break_even_per_kg_cop=snapshot.projected_break_even_per_kg_cop,
            weaned_calves_count=snapshot.weaned_calves_count,
            break_even_per_weaned_calf_cop=snapshot.break_even_per_weaned_calf_cop,
            total_dead_heads=snapshot.total_dead_heads,
            direct_mortality_loss_cop=snapshot.direct_mortality_loss_cop.to_total_cop(),
            hypothetical_break_even_without_deaths_cop=(
                snapshot.hypothetical_break_even_without_deaths_cop
            ),
            break_even_delta_due_to_mortality_cop=(
                snapshot.break_even_delta_due_to_mortality_cop
            ),
        )


class SimulateLotMarginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    simulated_unit_price_cop: StrictDecimal = Field(ge=Decimal("0"))
    basis: MarginSimulationBasis = MarginSimulationBasis.CURRENT
    as_of_date: date | None = None
    target_sale_weight_kg: StrictDecimal | None = Field(default=None, gt=Decimal("0"))


class LotMarginSimulationResponse(BaseModel):
    organization_id: UUID
    lot_id: UUID
    lot_type: FinancialLotType
    as_of_date: date
    basis: MarginSimulationBasis
    simulated_unit_price_cop: Decimal
    estimated_output_quantity: Decimal
    output_unit: str
    estimated_revenue_cop: Decimal
    net_cost_cop: Decimal
    estimated_profit_cop: Decimal
    estimated_margin_pct: Decimal | None
    unit_break_even_cop: Decimal | None

    @classmethod
    def from_snapshot(
        cls,
        snapshot: LotMarginSimulationSnapshot,
    ) -> "LotMarginSimulationResponse":
        return cls(
            organization_id=snapshot.organization_id,
            lot_id=snapshot.lot_id,
            lot_type=snapshot.lot_type,
            as_of_date=snapshot.as_of_date,
            basis=snapshot.basis,
            simulated_unit_price_cop=snapshot.simulated_unit_price_cop.to_total_cop(),
            estimated_output_quantity=snapshot.estimated_output_quantity,
            output_unit=snapshot.output_unit,
            estimated_revenue_cop=snapshot.estimated_revenue_cop.to_total_cop(),
            net_cost_cop=snapshot.net_cost_cop.to_total_cop(),
            estimated_profit_cop=snapshot.estimated_profit_cop.to_total_cop(),
            estimated_margin_pct=snapshot.estimated_margin_pct,
            unit_break_even_cop=snapshot.unit_break_even_cop,
        )
