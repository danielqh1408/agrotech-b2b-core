from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from src.modules.finance.domain.entities import LotExpense
from src.modules.finance.domain.enums import (
    ExpenseCategory,
    FinancialLotType,
    TimelineEventKind,
)
from src.shared.kernel.value_objects import INTERNAL_PRECISION, MoneyCOP, WeightKg


@dataclass(frozen=True, slots=True)
class LotTimelineEvent:
    event_id: UUID
    kind: TimelineEventKind
    head_delta: int
    weight_kg: WeightKg | None
    unit_cost_cop: MoneyCOP | None
    occurred_on: date
    occurred_at: datetime


@dataclass(frozen=True, slots=True)
class LotCostBreakdown:
    acquisition_and_transfer_in_cost_cop: MoneyCOP
    direct_expenses_non_inventory_cop: MoneyCOP
    inventory_consumption_expenses_cop: MoneyCOP
    capex_amortization_cop: MoneyCOP
    total_cost_cop: MoneyCOP
    expenses_by_category_cop: dict[ExpenseCategory, MoneyCOP]
    total_labor_hours: Decimal
    partial_sales_revenue_cop: MoneyCOP
    cull_sales_revenue_cop: MoneyCOP
    weaned_calves_count: int
    total_dead_heads: int


@dataclass(frozen=True, slots=True)
class BreakEvenMetrics:
    net_cost_cop: MoneyCOP
    net_remaining_cost_cop: MoneyCOP
    realized_profit_cop: MoneyCOP
    current_break_even_per_kg_cop: Decimal | None
    projected_break_even_per_kg_cop: Decimal | None
    break_even_per_weaned_calf_cop: Decimal | None


def calculate_lot_cost_breakdown(
    *,
    expenses: Sequence[LotExpense],
    events: Sequence[LotTimelineEvent],
    capex_amortization_cop: MoneyCOP,
    as_of_date: date,
) -> LotCostBreakdown:
    category_totals: dict[ExpenseCategory, MoneyCOP] = {
        category: MoneyCOP.zero() for category in ExpenseCategory
    }
    direct_non_inventory = MoneyCOP.zero()
    inventory_consumption = MoneyCOP.zero()
    total_labor_hours = Decimal("0.0000")

    for expense in expenses:
        if expense.incurred_on > as_of_date:
            continue
        category_totals[expense.category] = (
            category_totals[expense.category] + expense.amount_cop
        )
        if expense.category == ExpenseCategory.INVENTORY_CONSUMPTION:
            inventory_consumption = inventory_consumption + expense.amount_cop
        else:
            direct_non_inventory = direct_non_inventory + expense.amount_cop
        if expense.labor_hours is not None:
            total_labor_hours += expense.labor_hours

    acquisition_cost = MoneyCOP.zero()
    partial_sales = MoneyCOP.zero()
    cull_sales = MoneyCOP.zero()
    weaned_calves_count = 0
    total_dead_heads = 0

    for event in events:
        if event.occurred_on > as_of_date:
            continue
        if (
            event.kind in (TimelineEventKind.PURCHASE, TimelineEventKind.INTERNAL_TRANSFER_IN)
            and event.head_delta > 0
            and event.unit_cost_cop is not None
        ):
            acquisition_cost = acquisition_cost + event.unit_cost_cop.multiply(event.head_delta)
        elif (
            event.kind == TimelineEventKind.SALE
            and event.head_delta < 0
            and event.unit_cost_cop is not None
        ):
            partial_sales = partial_sales + event.unit_cost_cop.multiply(abs(event.head_delta))
        elif (
            event.kind == TimelineEventKind.CULL_SALE
            and event.head_delta < 0
            and event.unit_cost_cop is not None
        ):
            cull_sales = cull_sales + event.unit_cost_cop.multiply(abs(event.head_delta))
        elif event.kind in (
            TimelineEventKind.WEANING,
            TimelineEventKind.INTERNAL_TRANSFER_OUT,
        ):
            weaned_calves_count += abs(event.head_delta)
        elif event.kind == TimelineEventKind.DEATH:
            total_dead_heads += abs(event.head_delta)

    normalized_categories = {
        category: amount.as_total() for category, amount in category_totals.items()
    }
    acquisition_total = acquisition_cost.as_total()
    direct_non_inventory_total = direct_non_inventory.as_total()
    inventory_consumption_total = inventory_consumption.as_total()
    capex_total = capex_amortization_cop.as_total()
    total_cost = (
        acquisition_total
        + direct_non_inventory_total
        + inventory_consumption_total
        + capex_total
    ).as_total()

    return LotCostBreakdown(
        acquisition_and_transfer_in_cost_cop=acquisition_total,
        direct_expenses_non_inventory_cop=direct_non_inventory_total,
        inventory_consumption_expenses_cop=inventory_consumption_total,
        capex_amortization_cop=capex_total,
        total_cost_cop=total_cost,
        expenses_by_category_cop=normalized_categories,
        total_labor_hours=total_labor_hours.quantize(
            INTERNAL_PRECISION,
            rounding=ROUND_HALF_UP,
        ),
        partial_sales_revenue_cop=partial_sales.as_total(),
        cull_sales_revenue_cop=cull_sales.as_total(),
        weaned_calves_count=weaned_calves_count,
        total_dead_heads=total_dead_heads,
    )


def calculate_break_even_metrics(
    *,
    lot_type: FinancialLotType,
    breakdown: LotCostBreakdown,
    current_head_count: int,
    current_live_weight_kg: WeightKg,
    target_sale_weight_kg: WeightKg | None,
) -> BreakEvenMetrics:
    if lot_type == FinancialLotType.FATTENING:
        net_cost = (breakdown.total_cost_cop - breakdown.partial_sales_revenue_cop).as_total()
    else:
        net_cost = (breakdown.total_cost_cop - breakdown.cull_sales_revenue_cop).as_total()

    net_total_cop = net_cost.to_total_cop()
    net_remaining = MoneyCOP.from_total(max(Decimal("0.00"), net_total_cop))
    realized_profit = MoneyCOP.from_total(max(Decimal("0.00"), -net_total_cop))
    remaining_total = net_remaining.to_total_cop()

    if lot_type == FinancialLotType.FATTENING:
        if current_head_count > 0 and current_live_weight_kg.value > Decimal("0"):
            current_be: Decimal | None = (
                remaining_total / current_live_weight_kg.value
            ).quantize(INTERNAL_PRECISION, rounding=ROUND_HALF_UP)
        else:
            current_be = None

        if (
            current_head_count > 0
            and target_sale_weight_kg is not None
            and target_sale_weight_kg.value > Decimal("0")
        ):
            projected_biomass = Decimal(current_head_count) * target_sale_weight_kg.value
            projected_be: Decimal | None = (remaining_total / projected_biomass).quantize(
                INTERNAL_PRECISION,
                rounding=ROUND_HALF_UP,
            )
        else:
            projected_be = None

        return BreakEvenMetrics(
            net_cost_cop=net_cost,
            net_remaining_cost_cop=net_remaining,
            realized_profit_cop=realized_profit,
            current_break_even_per_kg_cop=current_be,
            projected_break_even_per_kg_cop=projected_be,
            break_even_per_weaned_calf_cop=None,
        )

    if breakdown.weaned_calves_count > 0:
        calf_be: Decimal | None = (
            remaining_total / Decimal(breakdown.weaned_calves_count)
        ).quantize(INTERNAL_PRECISION, rounding=ROUND_HALF_UP)
    else:
        calf_be = None

    return BreakEvenMetrics(
        net_cost_cop=net_cost,
        net_remaining_cost_cop=net_remaining,
        realized_profit_cop=realized_profit,
        current_break_even_per_kg_cop=None,
        projected_break_even_per_kg_cop=None,
        break_even_per_weaned_calf_cop=calf_be,
    )
