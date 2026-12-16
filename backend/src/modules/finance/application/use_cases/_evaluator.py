from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID

from src.modules.finance.domain.break_even_calculator import (
    BreakEvenMetrics,
    LotCostBreakdown,
    LotTimelineEvent,
    calculate_break_even_metrics,
    calculate_lot_cost_breakdown,
)
from src.modules.finance.domain.capex_amortizer import (
    ActiveFarmLotShare,
    calculate_total_capex_amortization_for_lot,
)
from src.modules.finance.domain.enums import FinancialLotType, TimelineEventKind
from src.modules.finance.domain.exceptions import TargetLotNotFoundError
from src.modules.finance.domain.mortality_loss_calculator import (
    MortalityEconomicImpact,
    calculate_mortality_economic_loss,
)
from src.modules.finance.domain.ports import FinanceUnitOfWorkPort
from src.modules.production.contracts import (
    LivestockEventSnapshot,
    LotSnapshot,
    ProductionQueryPort,
)
from src.shared.kernel.value_objects import WeightKg


@dataclass(frozen=True, slots=True)
class EvaluatedLotFinancials:
    lot: LotSnapshot
    lot_type: FinancialLotType
    as_of_date: date
    breakdown: LotCostBreakdown
    break_even: BreakEvenMetrics
    mortality: MortalityEconomicImpact


def map_financial_lot_type(lot: LotSnapshot) -> FinancialLotType:
    return FinancialLotType(lot.lot_type.value)


def map_timeline_events(
    events: list[LivestockEventSnapshot],
) -> list[LotTimelineEvent]:
    return [
        LotTimelineEvent(
            event_id=event.id,
            kind=TimelineEventKind(event.event_type.value),
            head_delta=event.head_delta,
            weight_kg=event.weight_kg,
            unit_cost_cop=event.unit_cost_cop,
            occurred_on=event.occurred_at.date(),
            occurred_at=event.occurred_at,
        )
        for event in events
    ]


async def evaluate_lot_financials(
    uow: FinanceUnitOfWorkPort,
    production_query: ProductionQueryPort,
    *,
    lot_id: UUID,
    as_of_date: date | None,
    target_sale_weight_kg: WeightKg | None,
) -> EvaluatedLotFinancials:
    lot = await production_query.get_lot(uow.organization_id, lot_id)
    if lot is None:
        raise TargetLotNotFoundError(f"Production lot '{lot_id}' was not found")

    all_events = await production_query.list_lot_events(uow.organization_id, lot_id)
    active_farm_lots = await production_query.list_active_lots(
        uow.organization_id,
        farm_id=lot.farm_id,
    )

    async with uow:
        expenses = await uow.expenses.list_by_lot_id(lot_id)
        capex_assets = await uow.capex_assets.list_all()

    resolved_as_of_date = as_of_date or datetime.now(UTC).date()
    period_start = lot.opened_at.date()
    capex_end_cap = (
        min(resolved_as_of_date, lot.closed_at.date())
        if lot.status.value == "CLOSED" and lot.closed_at is not None
        else resolved_as_of_date
    )

    farm_shares = [
        ActiveFarmLotShare(lot_id=item.id, head_count=item.current_head_count)
        for item in active_farm_lots
    ]
    capex_amortization = calculate_total_capex_amortization_for_lot(
        capex_assets,
        lot_id=lot.id,
        period_start=period_start,
        as_of_date=capex_end_cap,
        active_farm_lots=farm_shares,
    )

    timeline_events = map_timeline_events(all_events)
    lot_type = map_financial_lot_type(lot)
    breakdown = calculate_lot_cost_breakdown(
        expenses=expenses,
        events=timeline_events,
        capex_amortization_cop=capex_amortization,
        as_of_date=resolved_as_of_date,
    )
    break_even = calculate_break_even_metrics(
        lot_type=lot_type,
        breakdown=breakdown,
        current_head_count=lot.current_head_count,
        current_live_weight_kg=lot.current_total_weight_kg,
        target_sale_weight_kg=target_sale_weight_kg,
    )
    mortality = calculate_mortality_economic_loss(
        lot_id=lot.id,
        lot_type=lot_type,
        period_start=period_start,
        as_of_date=resolved_as_of_date,
        capex_end_cap=capex_end_cap,
        current_head_count=lot.current_head_count,
        current_live_weight_kg=lot.current_total_weight_kg,
        expenses=expenses,
        capex_assets=capex_assets,
        active_farm_lots=farm_shares,
        all_events=timeline_events,
        breakdown=breakdown,
        break_even=break_even,
    )
    return EvaluatedLotFinancials(
        lot=lot,
        lot_type=lot_type,
        as_of_date=resolved_as_of_date,
        breakdown=breakdown,
        break_even=break_even,
        mortality=mortality,
    )
