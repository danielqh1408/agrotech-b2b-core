from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from src.modules.finance.domain import (
    ActiveFarmLotShare,
    CapexAllocationMethod,
    CapexAsset,
    ExpenseCategory,
    FinancialLotType,
    InvalidFinanceFieldError,
    InvalidMarginSimulationError,
    LotExpense,
    LotTimelineEvent,
    MarginSimulationBasis,
    ReservedExpenseCategoryError,
    TimelineEventKind,
    calculate_asset_amortization_for_lot,
    calculate_break_even_metrics,
    calculate_lot_cost_breakdown,
    calculate_mortality_economic_loss,
    calculate_total_capex_amortization_for_lot,
    simulate_lot_sale_margin,
)
from src.shared.kernel.value_objects import MoneyCOP, WeightKg


def test_lot_expense_invariants_and_unpaid_labor() -> None:
    org_id = uuid4()
    lot_id = uuid4()
    now = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)

    with pytest.raises(ReservedExpenseCategoryError):
        LotExpense.create_direct(
            expense_id=uuid4(),
            organization_id=org_id,
            lot_id=lot_id,
            client_event_id=uuid4(),
            category=ExpenseCategory.INVENTORY_CONSUMPTION,
            amount_cop=MoneyCOP.from_total(Decimal("50000.00")),
            labor_hours=None,
            description="Should fail",
            incurred_on=date(2026, 12, 10),
            created_at=now,
        )

    with pytest.raises(InvalidFinanceFieldError):
        LotExpense.create_direct(
            expense_id=uuid4(),
            organization_id=org_id,
            lot_id=lot_id,
            client_event_id=uuid4(),
            category=ExpenseCategory.VETERINARY,
            amount_cop=MoneyCOP.zero(),
            labor_hours=None,
            description="Zero non-labor must fail",
            incurred_on=date(2026, 12, 10),
            created_at=now,
        )

    with pytest.raises(InvalidFinanceFieldError):
        LotExpense.create_direct(
            expense_id=uuid4(),
            organization_id=org_id,
            lot_id=lot_id,
            client_event_id=uuid4(),
            category=ExpenseCategory.FEED_MINERALS,
            amount_cop=MoneyCOP.from_total(Decimal("10000.00")),
            labor_hours=Decimal("2.0000"),
            description="Labor hours on non-labor",
            incurred_on=date(2026, 12, 10),
            created_at=now,
        )

    with pytest.raises(InvalidFinanceFieldError):
        LotExpense.create_direct(
            expense_id=uuid4(),
            organization_id=org_id,
            lot_id=lot_id,
            client_event_id=uuid4(),
            category=ExpenseCategory.LABOR,
            amount_cop=MoneyCOP.zero(),
            labor_hours=None,
            description="Zero labor without hours",
            incurred_on=date(2026, 12, 10),
            created_at=now,
        )

    with pytest.raises(TypeError):
        LotExpense.create_direct(
            expense_id=uuid4(),
            organization_id=org_id,
            lot_id=lot_id,
            client_event_id=uuid4(),
            category=ExpenseCategory.LABOR,
            amount_cop=MoneyCOP.zero(),
            labor_hours=8.5,
            description="Float labor hours",
            incurred_on=date(2026, 12, 10),
            created_at=now,
        )

    unpaid_labor = LotExpense.create_direct(
        expense_id=uuid4(),
        organization_id=org_id,
        lot_id=lot_id,
        client_event_id=uuid4(),
        category=ExpenseCategory.LABOR,
        amount_cop=MoneyCOP.zero(),
        labor_hours=Decimal("8.00"),
        description="Owner fence repair",
        incurred_on=date(2026, 12, 10),
        created_at=now,
    )
    assert unpaid_labor.amount_cop.to_total_cop() == Decimal("0.00")
    assert unpaid_labor.labor_hours == Decimal("8.0000")

    source_id = uuid4()
    inv_a = LotExpense.create_from_inventory_consumption(
        expense_id=uuid4(),
        organization_id=org_id,
        lot_id=lot_id,
        source_event_id=source_id,
        amount_cop=MoneyCOP.from_total(Decimal("37500.00")),
        description="Sal Mineralizada",
        incurred_on=date(2026, 12, 10),
        created_at=now,
    )
    inv_b = LotExpense.create_from_inventory_consumption(
        expense_id=uuid4(),
        organization_id=org_id,
        lot_id=lot_id,
        source_event_id=source_id,
        amount_cop=MoneyCOP.from_total(Decimal("37500.00")),
        description="Sal Mineralizada",
        incurred_on=date(2026, 12, 10),
        created_at=now,
    )
    assert inv_a.client_event_id == inv_b.client_event_id
    assert inv_a.source_event_id == source_id


def test_capex_linear_amortization_and_proration_spreadsheet_parity() -> None:
    org_id = uuid4()
    lot_a = uuid4()
    lot_b = uuid4()
    now = datetime(2026, 1, 1, 8, 0, tzinfo=UTC)

    direct_asset = CapexAsset.create(
        asset_id=uuid4(),
        organization_id=org_id,
        name="Electric Fence Direct",
        initial_cost_cop=MoneyCOP.from_total(Decimal("1800000.00")),
        useful_life_months=12,
        start_date=date(2026, 1, 1),
        allocation_method=CapexAllocationMethod.BY_HEAD_COUNT,
        target_lot_id=lot_a,
        created_at=now,
    )
    assert direct_asset.useful_life_days == 360
    assert direct_asset.daily_amortization_rate.amount == Decimal("5000.0000")
    assert direct_asset.amortization_end_date == date(2026, 12, 26)

    before_start = calculate_asset_amortization_for_lot(
        direct_asset,
        lot_id=lot_a,
        period_start=date(2025, 12, 1),
        as_of_date=date(2025, 12, 31),
        active_farm_lots=[ActiveFarmLotShare(lot_id=lot_a, head_count=20)],
    )
    assert before_start.active_days == 0
    assert before_start.allocated_amount_cop == MoneyCOP.zero()

    thirty_days = calculate_asset_amortization_for_lot(
        direct_asset,
        lot_id=lot_a,
        period_start=date(2026, 1, 1),
        as_of_date=date(2026, 1, 30),
        active_farm_lots=[ActiveFarmLotShare(lot_id=lot_a, head_count=20)],
    )
    assert thirty_days.active_days == 30
    assert thirty_days.allocated_amount_cop.amount == Decimal("150000.0000")

    non_target = calculate_asset_amortization_for_lot(
        direct_asset,
        lot_id=lot_b,
        period_start=date(2026, 1, 1),
        as_of_date=date(2026, 1, 30),
        active_farm_lots=[ActiveFarmLotShare(lot_id=lot_b, head_count=30)],
    )
    assert non_target.allocated_amount_cop == MoneyCOP.zero()

    past_life = calculate_asset_amortization_for_lot(
        direct_asset,
        lot_id=lot_a,
        period_start=date(2026, 1, 1),
        as_of_date=date(2028, 12, 31),
        active_farm_lots=[ActiveFarmLotShare(lot_id=lot_a, head_count=20)],
    )
    assert past_life.active_days == 360
    assert past_life.allocated_amount_cop.amount == Decimal("1800000.0000")

    shared_by_head = CapexAsset.create(
        asset_id=uuid4(),
        organization_id=org_id,
        name="Corral Scale",
        initial_cost_cop=MoneyCOP.from_total(Decimal("3600000.00")),
        useful_life_months=12,
        start_date=date(2026, 1, 1),
        allocation_method=CapexAllocationMethod.BY_HEAD_COUNT,
        target_lot_id=None,
        created_at=now,
    )
    shared_equal = CapexAsset.create(
        asset_id=uuid4(),
        organization_id=org_id,
        name="Water Pump",
        initial_cost_cop=MoneyCOP.from_total(Decimal("900000.00")),
        useful_life_months=3,
        start_date=date(2026, 1, 1),
        allocation_method=CapexAllocationMethod.EQUAL_PER_LOT,
        target_lot_id=None,
        created_at=now,
    )

    shares = [
        ActiveFarmLotShare(lot_id=lot_a, head_count=30),
        ActiveFarmLotShare(lot_id=lot_b, head_count=70),
    ]
    total_lot_a = calculate_total_capex_amortization_for_lot(
        [shared_by_head, shared_equal],
        lot_id=lot_a,
        period_start=date(2026, 1, 1),
        as_of_date=date(2026, 1, 10),
        active_farm_lots=shares,
    )
    assert total_lot_a.to_total_cop() == Decimal("80000.00")

    zero_denom = calculate_total_capex_amortization_for_lot(
        [shared_by_head, shared_equal],
        lot_id=lot_a,
        period_start=date(2026, 1, 1),
        as_of_date=date(2026, 1, 10),
        active_farm_lots=[],
    )
    assert zero_denom.to_total_cop() == Decimal("0.00")


def test_fattening_break_even_and_recovered_lot_parity() -> None:
    org_id = uuid4()
    lot_id = uuid4()
    now = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)

    expenses = [
        LotExpense.create_direct(
            expense_id=uuid4(),
            organization_id=org_id,
            lot_id=lot_id,
            client_event_id=uuid4(),
            category=ExpenseCategory.FEED_MINERALS,
            amount_cop=MoneyCOP.from_total(Decimal("2500000.00")),
            labor_hours=None,
            description="Concentrate",
            incurred_on=date(2026, 12, 5),
            created_at=now,
        ),
        LotExpense.create_direct(
            expense_id=uuid4(),
            organization_id=org_id,
            lot_id=lot_id,
            client_event_id=uuid4(),
            category=ExpenseCategory.LABOR,
            amount_cop=MoneyCOP.zero(),
            labor_hours=Decimal("12.50"),
            description="Owner management",
            incurred_on=date(2026, 12, 6),
            created_at=now,
        ),
        LotExpense.create_from_inventory_consumption(
            expense_id=uuid4(),
            organization_id=org_id,
            lot_id=lot_id,
            source_event_id=uuid4(),
            amount_cop=MoneyCOP.from_total(Decimal("1500000.00")),
            description="Sal 8%",
            incurred_on=date(2026, 12, 7),
            created_at=now,
        ),
    ]
    events = [
        LotTimelineEvent(
            event_id=uuid4(),
            kind=TimelineEventKind.PURCHASE,
            head_delta=20,
            weight_kg=WeightKg(Decimal("300.0000")),
            unit_cost_cop=MoneyCOP(Decimal("1800000.0000")),
            occurred_on=date(2026, 12, 1),
            occurred_at=now,
        ),
        LotTimelineEvent(
            event_id=uuid4(),
            kind=TimelineEventKind.SALE,
            head_delta=-5,
            weight_kg=WeightKg(Decimal("420.0000")),
            unit_cost_cop=MoneyCOP(Decimal("3200000.0000")),
            occurred_on=date(2026, 12, 10),
            occurred_at=datetime(2026, 12, 10, 9, 0, tzinfo=UTC),
        ),
    ]

    breakdown = calculate_lot_cost_breakdown(
        expenses=expenses,
        events=events,
        capex_amortization_cop=MoneyCOP.from_total(Decimal("500000.00")),
        as_of_date=date(2026, 12, 15),
    )
    assert breakdown.acquisition_and_transfer_in_cost_cop.to_total_cop() == Decimal("36000000.00")
    assert breakdown.direct_expenses_non_inventory_cop.to_total_cop() == Decimal("2500000.00")
    assert breakdown.inventory_consumption_expenses_cop.to_total_cop() == Decimal("1500000.00")
    assert breakdown.capex_amortization_cop.to_total_cop() == Decimal("500000.00")
    assert breakdown.total_cost_cop.to_total_cop() == Decimal("40500000.00")
    assert breakdown.total_labor_hours == Decimal("12.5000")
    assert breakdown.partial_sales_revenue_cop.to_total_cop() == Decimal("16000000.00")

    metrics = calculate_break_even_metrics(
        lot_type=FinancialLotType.FATTENING,
        breakdown=breakdown,
        current_head_count=15,
        current_live_weight_kg=WeightKg(Decimal("5400.0000")),
        target_sale_weight_kg=WeightKg(Decimal("450.0000")),
    )
    assert metrics.net_cost_cop.to_total_cop() == Decimal("24500000.00")
    assert metrics.net_remaining_cost_cop.to_total_cop() == Decimal("24500000.00")
    assert metrics.realized_profit_cop.to_total_cop() == Decimal("0.00")
    assert metrics.current_break_even_per_kg_cop == Decimal("4537.0370")
    assert metrics.projected_break_even_per_kg_cop == Decimal("3629.6296")
    assert metrics.break_even_per_weaned_calf_cop is None

    profitable_breakdown = calculate_lot_cost_breakdown(
        expenses=expenses,
        events=[
            events[0],
            LotTimelineEvent(
                event_id=uuid4(),
                kind=TimelineEventKind.SALE,
                head_delta=-10,
                weight_kg=WeightKg(Decimal("450.0000")),
                unit_cost_cop=MoneyCOP(Decimal("4500000.0000")),
                occurred_on=date(2026, 12, 12),
                occurred_at=datetime(2026, 12, 12, 9, 0, tzinfo=UTC),
            ),
        ],
        capex_amortization_cop=MoneyCOP.from_total(Decimal("500000.00")),
        as_of_date=date(2026, 12, 15),
    )
    profitable_metrics = calculate_break_even_metrics(
        lot_type=FinancialLotType.FATTENING,
        breakdown=profitable_breakdown,
        current_head_count=10,
        current_live_weight_kg=WeightKg(Decimal("3800.0000")),
        target_sale_weight_kg=WeightKg(Decimal("450.0000")),
    )
    assert profitable_metrics.net_cost_cop.to_total_cop() == Decimal("-4500000.00")
    assert profitable_metrics.net_remaining_cost_cop.to_total_cop() == Decimal("0.00")
    assert profitable_metrics.realized_profit_cop.to_total_cop() == Decimal("4500000.00")
    assert profitable_metrics.current_break_even_per_kg_cop == Decimal("0.0000")
    assert profitable_metrics.projected_break_even_per_kg_cop == Decimal("0.0000")

    empty_metrics = calculate_break_even_metrics(
        lot_type=FinancialLotType.FATTENING,
        breakdown=breakdown,
        current_head_count=0,
        current_live_weight_kg=WeightKg.zero(),
        target_sale_weight_kg=WeightKg(Decimal("450.0000")),
    )
    assert empty_metrics.current_break_even_per_kg_cop is None
    assert empty_metrics.projected_break_even_per_kg_cop is None


def test_breeding_break_even_and_chronological_mortality_loss_parity() -> None:
    org_id = uuid4()
    lot_id = uuid4()
    day_1 = datetime(2026, 1, 1, 8, 0, tzinfo=UTC)

    expenses = [
        LotExpense.create_direct(
            expense_id=uuid4(),
            organization_id=org_id,
            lot_id=lot_id,
            client_event_id=uuid4(),
            category=ExpenseCategory.PASTURE_RENT,
            amount_cop=MoneyCOP.from_total(Decimal("2000000.00")),
            labor_hours=None,
            description="Pasture month 1",
            incurred_on=date(2026, 1, 10),
            created_at=day_1,
        ),
        LotExpense.create_direct(
            expense_id=uuid4(),
            organization_id=org_id,
            lot_id=lot_id,
            client_event_id=uuid4(),
            category=ExpenseCategory.VETERINARY,
            amount_cop=MoneyCOP.from_total(Decimal("1800000.00")),
            labor_hours=None,
            description="Sanitation month 1",
            incurred_on=date(2026, 1, 20),
            created_at=day_1,
        ),
    ]
    fattening_events = [
        LotTimelineEvent(
            event_id=uuid4(),
            kind=TimelineEventKind.PURCHASE,
            head_delta=20,
            weight_kg=WeightKg(Decimal("250.0000")),
            unit_cost_cop=MoneyCOP(Decimal("1500000.0000")),
            occurred_on=date(2026, 1, 1),
            occurred_at=datetime(2026, 1, 1, 8, 0, tzinfo=UTC),
        ),
        LotTimelineEvent(
            event_id=uuid4(),
            kind=TimelineEventKind.DEATH,
            head_delta=-2,
            weight_kg=None,
            unit_cost_cop=None,
            occurred_on=date(2026, 1, 15),
            occurred_at=datetime(2026, 1, 15, 8, 0, tzinfo=UTC),
        ),
        LotTimelineEvent(
            event_id=uuid4(),
            kind=TimelineEventKind.DEATH,
            head_delta=-1,
            weight_kg=None,
            unit_cost_cop=None,
            occurred_on=date(2026, 1, 25),
            occurred_at=datetime(2026, 1, 25, 8, 0, tzinfo=UTC),
        ),
    ]
    breakdown = calculate_lot_cost_breakdown(
        expenses=expenses,
        events=fattening_events,
        capex_amortization_cop=MoneyCOP.zero(),
        as_of_date=date(2026, 1, 31),
    )
    break_even = calculate_break_even_metrics(
        lot_type=FinancialLotType.FATTENING,
        breakdown=breakdown,
        current_head_count=17,
        current_live_weight_kg=WeightKg(Decimal("5100.0000")),
        target_sale_weight_kg=None,
    )
    mortality = calculate_mortality_economic_loss(
        lot_id=lot_id,
        lot_type=FinancialLotType.FATTENING,
        period_start=date(2026, 1, 1),
        as_of_date=date(2026, 1, 31),
        capex_end_cap=date(2026, 1, 31),
        current_head_count=17,
        current_live_weight_kg=WeightKg(Decimal("5100.0000")),
        expenses=expenses,
        capex_assets=[],
        active_farm_lots=[ActiveFarmLotShare(lot_id=lot_id, head_count=17)],
        all_events=fattening_events,
        breakdown=breakdown,
        break_even=break_even,
    )
    assert mortality.total_dead_heads == 3
    assert mortality.direct_mortality_loss_cop.to_total_cop() == Decimal("5077777.78")
    assert break_even.current_break_even_per_kg_cop == Decimal("6627.4510")
    assert mortality.hypothetical_break_even_without_deaths_cop == Decimal("5633.3333")
    assert mortality.break_even_delta_due_to_mortality_cop == Decimal("994.1177")

    breeding_events = [
        LotTimelineEvent(
            event_id=uuid4(),
            kind=TimelineEventKind.PURCHASE,
            head_delta=10,
            weight_kg=WeightKg(Decimal("380.0000")),
            unit_cost_cop=MoneyCOP(Decimal("2000000.0000")),
            occurred_on=date(2026, 1, 1),
            occurred_at=datetime(2026, 1, 1, 8, 0, tzinfo=UTC),
        ),
        LotTimelineEvent(
            event_id=uuid4(),
            kind=TimelineEventKind.CULL_SALE,
            head_delta=-1,
            weight_kg=WeightKg(Decimal("400.0000")),
            unit_cost_cop=MoneyCOP(Decimal("2800000.0000")),
            occurred_on=date(2026, 1, 12),
            occurred_at=datetime(2026, 1, 12, 8, 0, tzinfo=UTC),
        ),
        LotTimelineEvent(
            event_id=uuid4(),
            kind=TimelineEventKind.WEANING,
            head_delta=0,
            weight_kg=WeightKg(Decimal("180.0000")),
            unit_cost_cop=None,
            occurred_on=date(2026, 1, 22),
            occurred_at=datetime(2026, 1, 22, 8, 0, tzinfo=UTC),
        ),
        LotTimelineEvent(
            event_id=uuid4(),
            kind=TimelineEventKind.INTERNAL_TRANSFER_OUT,
            head_delta=-7,
            weight_kg=WeightKg(Decimal("180.0000")),
            unit_cost_cop=MoneyCOP(Decimal("1500000.0000")),
            occurred_on=date(2026, 1, 28),
            occurred_at=datetime(2026, 1, 28, 8, 0, tzinfo=UTC),
        ),
    ]
    breeding_breakdown = calculate_lot_cost_breakdown(
        expenses=expenses,
        events=breeding_events,
        capex_amortization_cop=MoneyCOP.zero(),
        as_of_date=date(2026, 1, 31),
    )
    assert breeding_breakdown.weaned_calves_count == 7
    assert breeding_breakdown.cull_sales_revenue_cop.to_total_cop() == Decimal("2800000.00")
    breeding_be = calculate_break_even_metrics(
        lot_type=FinancialLotType.BREEDING,
        breakdown=breeding_breakdown,
        current_head_count=2,
        current_live_weight_kg=WeightKg(Decimal("760.0000")),
        target_sale_weight_kg=None,
    )
    assert breeding_be.net_cost_cop.to_total_cop() == Decimal("21000000.00")
    assert breeding_be.break_even_per_weaned_calf_cop == Decimal("3000000.0000")

    zero_weaned_breakdown = calculate_lot_cost_breakdown(
        expenses=expenses,
        events=[breeding_events[0]],
        capex_amortization_cop=MoneyCOP.zero(),
        as_of_date=date(2026, 1, 31),
    )
    zero_weaned_be = calculate_break_even_metrics(
        lot_type=FinancialLotType.BREEDING,
        breakdown=zero_weaned_breakdown,
        current_head_count=10,
        current_live_weight_kg=WeightKg(Decimal("3800.0000")),
        target_sale_weight_kg=None,
    )
    assert zero_weaned_be.break_even_per_weaned_calf_cop is None


def test_margin_simulator_fattening_and_breeding() -> None:
    org_id = uuid4()
    lot_id = uuid4()
    now = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    expenses = [
        LotExpense.create_direct(
            expense_id=uuid4(),
            organization_id=org_id,
            lot_id=lot_id,
            client_event_id=uuid4(),
            category=ExpenseCategory.FEED_MINERALS,
            amount_cop=MoneyCOP.from_total(Decimal("2000000.00")),
            labor_hours=None,
            description="Feed",
            incurred_on=date(2026, 12, 2),
            created_at=now,
        )
    ]
    events = [
        LotTimelineEvent(
            event_id=uuid4(),
            kind=TimelineEventKind.PURCHASE,
            head_delta=10,
            weight_kg=WeightKg(Decimal("300.0000")),
            unit_cost_cop=MoneyCOP(Decimal("1800000.0000")),
            occurred_on=date(2026, 12, 1),
            occurred_at=now,
        )
    ]
    breakdown = calculate_lot_cost_breakdown(
        expenses=expenses,
        events=events,
        capex_amortization_cop=MoneyCOP.zero(),
        as_of_date=date(2026, 12, 10),
    )
    break_even = calculate_break_even_metrics(
        lot_type=FinancialLotType.FATTENING,
        breakdown=breakdown,
        current_head_count=10,
        current_live_weight_kg=WeightKg(Decimal("4000.0000")),
        target_sale_weight_kg=WeightKg(Decimal("450.0000")),
    )
    assert break_even.current_break_even_per_kg_cop == Decimal("5000.0000")

    current_sim = simulate_lot_sale_margin(
        lot_type=FinancialLotType.FATTENING,
        basis=MarginSimulationBasis.CURRENT,
        simulated_unit_price_cop=MoneyCOP.from_total(Decimal("6250.00")),
        current_head_count=10,
        current_live_weight_kg=WeightKg(Decimal("4000.0000")),
        target_sale_weight_kg=None,
        breakdown=breakdown,
        break_even=break_even,
    )
    assert current_sim.estimated_output_quantity == Decimal("4000.0000")
    assert current_sim.estimated_revenue_cop.to_total_cop() == Decimal("25000000.00")
    assert current_sim.estimated_profit_cop.to_total_cop() == Decimal("5000000.00")
    assert current_sim.estimated_margin_pct == Decimal("20.0000")

    projected_sim = simulate_lot_sale_margin(
        lot_type=FinancialLotType.FATTENING,
        basis=MarginSimulationBasis.PROJECTED,
        simulated_unit_price_cop=MoneyCOP.from_total(Decimal("6000.00")),
        current_head_count=10,
        current_live_weight_kg=WeightKg(Decimal("4000.0000")),
        target_sale_weight_kg=WeightKg(Decimal("450.0000")),
        breakdown=breakdown,
        break_even=break_even,
    )
    assert projected_sim.estimated_output_quantity == Decimal("4500.0000")
    assert projected_sim.estimated_revenue_cop.to_total_cop() == Decimal("27000000.00")
    assert projected_sim.estimated_profit_cop.to_total_cop() == Decimal("7000000.00")

    zero_price_sim = simulate_lot_sale_margin(
        lot_type=FinancialLotType.FATTENING,
        basis=MarginSimulationBasis.CURRENT,
        simulated_unit_price_cop=MoneyCOP.zero(),
        current_head_count=10,
        current_live_weight_kg=WeightKg(Decimal("4000.0000")),
        target_sale_weight_kg=None,
        breakdown=breakdown,
        break_even=break_even,
    )
    assert zero_price_sim.estimated_margin_pct is None

    with pytest.raises(InvalidMarginSimulationError):
        simulate_lot_sale_margin(
            lot_type=FinancialLotType.FATTENING,
            basis=MarginSimulationBasis.PROJECTED,
            simulated_unit_price_cop=MoneyCOP.from_total(Decimal("6000.00")),
            current_head_count=10,
            current_live_weight_kg=WeightKg(Decimal("4000.0000")),
            target_sale_weight_kg=None,
            breakdown=breakdown,
            break_even=break_even,
        )

    with pytest.raises(InvalidMarginSimulationError):
        simulate_lot_sale_margin(
            lot_type=FinancialLotType.BREEDING,
            basis=MarginSimulationBasis.PROJECTED,
            simulated_unit_price_cop=MoneyCOP.from_total(Decimal("1500000.00")),
            current_head_count=10,
            current_live_weight_kg=WeightKg(Decimal("3000.0000")),
            target_sale_weight_kg=WeightKg(Decimal("200.0000")),
            breakdown=breakdown,
            break_even=break_even,
        )
