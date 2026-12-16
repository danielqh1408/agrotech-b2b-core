from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from src.modules.finance.domain.break_even_calculator import (
    BreakEvenMetrics,
    LotCostBreakdown,
    LotTimelineEvent,
)
from src.modules.finance.domain.capex_amortizer import (
    ActiveFarmLotShare,
    calculate_total_capex_amortization_for_lot,
)
from src.modules.finance.domain.entities import CapexAsset, LotExpense
from src.modules.finance.domain.enums import FinancialLotType, TimelineEventKind
from src.shared.kernel.value_objects import INTERNAL_PRECISION, MoneyCOP, WeightKg


@dataclass(frozen=True, slots=True)
class MortalityEconomicImpact:
    total_dead_heads: int
    direct_mortality_loss_cop: MoneyCOP
    hypothetical_break_even_without_deaths_cop: Decimal | None
    break_even_delta_due_to_mortality_cop: Decimal | None


def calculate_mortality_economic_loss(
    *,
    lot_id: UUID,
    lot_type: FinancialLotType,
    period_start: date,
    as_of_date: date,
    capex_end_cap: date,
    current_head_count: int,
    current_live_weight_kg: WeightKg,
    expenses: Sequence[LotExpense],
    capex_assets: Sequence[CapexAsset],
    active_farm_lots: Sequence[ActiveFarmLotShare],
    all_events: Sequence[LotTimelineEvent],
    breakdown: LotCostBreakdown,
    break_even: BreakEvenMetrics,
) -> MortalityEconomicImpact:
    ordered_events = sorted(
        all_events,
        key=lambda event: (event.occurred_at, event.event_id),
    )
    opening_head_count = max(
        0,
        current_head_count - sum(event.head_delta for event in ordered_events),
    )
    running_heads = opening_head_count
    running_acquisition_cost = MoneyCOP.zero()
    total_mortality_loss = MoneyCOP.zero()

    for event in ordered_events:
        if event.occurred_on > as_of_date:
            break
        if event.kind == TimelineEventKind.DEATH:
            dead_heads = abs(event.head_delta)
            surviving_before = running_heads
            if surviving_before > 0 and dead_heads > 0:
                expenses_up_to_d = MoneyCOP.zero()
                for expense in expenses:
                    if expense.incurred_on <= event.occurred_on:
                        expenses_up_to_d = expenses_up_to_d + expense.amount_cop
                capex_up_to_d = calculate_total_capex_amortization_for_lot(
                    capex_assets,
                    lot_id=lot_id,
                    period_start=period_start,
                    as_of_date=min(event.occurred_on, capex_end_cap),
                    active_farm_lots=active_farm_lots,
                )
                accumulated_cost_on_d = (
                    running_acquisition_cost.as_total()
                    + expenses_up_to_d.as_total()
                    + capex_up_to_d
                ).as_total()
                pre_death_unit_cost = accumulated_cost_on_d.divide(surviving_before)
                total_mortality_loss = total_mortality_loss + pre_death_unit_cost.multiply(
                    dead_heads
                )
            running_heads += event.head_delta
        else:
            running_heads += event.head_delta
            if (
                event.kind
                in (TimelineEventKind.PURCHASE, TimelineEventKind.INTERNAL_TRANSFER_IN)
                and event.head_delta > 0
                and event.unit_cost_cop is not None
            ):
                running_acquisition_cost = (
                    running_acquisition_cost
                    + event.unit_cost_cop.multiply(event.head_delta)
                )

    total_dead_heads = breakdown.total_dead_heads
    remaining_total = break_even.net_remaining_cost_cop.to_total_cop()

    if lot_type == FinancialLotType.FATTENING:
        real_be = break_even.current_break_even_per_kg_cop
        if (
            real_be is None
            or current_head_count <= 0
            or current_live_weight_kg.value <= Decimal("0")
        ):
            hypothetical_be: Decimal | None = None
            delta: Decimal | None = None
        elif total_dead_heads == 0:
            hypothetical_be = real_be
            delta = Decimal("0.0000")
        else:
            hypothetical_weight = (
                current_live_weight_kg.value
                * Decimal(current_head_count + total_dead_heads)
            ) / Decimal(current_head_count)
            hypothetical_be = (remaining_total / hypothetical_weight).quantize(
                INTERNAL_PRECISION,
                rounding=ROUND_HALF_UP,
            )
            delta = (real_be - hypothetical_be).quantize(
                INTERNAL_PRECISION,
                rounding=ROUND_HALF_UP,
            )
    else:
        real_be = break_even.break_even_per_weaned_calf_cop
        if real_be is None or breakdown.weaned_calves_count <= 0:
            hypothetical_be = None
            delta = None
        elif total_dead_heads == 0:
            hypothetical_be = real_be
            delta = Decimal("0.0000")
        else:
            hypothetical_weaned = breakdown.weaned_calves_count + total_dead_heads
            hypothetical_be = (remaining_total / Decimal(hypothetical_weaned)).quantize(
                INTERNAL_PRECISION,
                rounding=ROUND_HALF_UP,
            )
            delta = (real_be - hypothetical_be).quantize(
                INTERNAL_PRECISION,
                rounding=ROUND_HALF_UP,
            )

    return MortalityEconomicImpact(
        total_dead_heads=total_dead_heads,
        direct_mortality_loss_cop=total_mortality_loss.as_total(),
        hypothetical_break_even_without_deaths_cop=hypothetical_be,
        break_even_delta_due_to_mortality_cop=delta,
    )
