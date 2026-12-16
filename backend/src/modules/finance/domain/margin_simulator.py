from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from src.modules.finance.domain.break_even_calculator import (
    BreakEvenMetrics,
    LotCostBreakdown,
)
from src.modules.finance.domain.enums import FinancialLotType, MarginSimulationBasis
from src.modules.finance.domain.exceptions import InvalidMarginSimulationError
from src.modules.finance.domain.value_objects import require_non_negative_money
from src.shared.kernel.value_objects import INTERNAL_PRECISION, MoneyCOP, WeightKg


@dataclass(frozen=True, slots=True)
class MarginSimulationResult:
    basis: MarginSimulationBasis
    simulated_unit_price_cop: MoneyCOP
    estimated_output_quantity: Decimal
    output_unit: str
    estimated_revenue_cop: MoneyCOP
    net_cost_cop: MoneyCOP
    estimated_profit_cop: MoneyCOP
    estimated_margin_pct: Decimal | None
    unit_break_even_cop: Decimal | None


def simulate_lot_sale_margin(
    *,
    lot_type: FinancialLotType,
    basis: MarginSimulationBasis,
    simulated_unit_price_cop: MoneyCOP,
    current_head_count: int,
    current_live_weight_kg: WeightKg,
    target_sale_weight_kg: WeightKg | None,
    breakdown: LotCostBreakdown,
    break_even: BreakEvenMetrics,
) -> MarginSimulationResult:
    require_non_negative_money(simulated_unit_price_cop, "simulated_unit_price_cop")
    if not isinstance(basis, MarginSimulationBasis):
        raise InvalidMarginSimulationError("Invalid margin simulation basis")

    if lot_type == FinancialLotType.FATTENING:
        output_unit = "KG"
        if basis == MarginSimulationBasis.CURRENT:
            output_qty = (
                current_live_weight_kg.value
                if current_head_count > 0
                else Decimal("0.0000")
            )
            unit_be = break_even.current_break_even_per_kg_cop
        else:
            if (
                target_sale_weight_kg is None
                or target_sale_weight_kg.value <= Decimal("0")
            ):
                raise InvalidMarginSimulationError(
                    "target_sale_weight_kg is required for PROJECTED fattening simulation"
                )
            output_qty = (
                Decimal(current_head_count) * target_sale_weight_kg.value
            ).quantize(INTERNAL_PRECISION, rounding=ROUND_HALF_UP)
            unit_be = break_even.projected_break_even_per_kg_cop
    else:
        if basis != MarginSimulationBasis.CURRENT:
            raise InvalidMarginSimulationError(
                "BREEDING margin simulation only supports CURRENT basis"
            )
        output_unit = "WEANED_CALF"
        output_qty = Decimal(breakdown.weaned_calves_count).quantize(
            INTERNAL_PRECISION,
            rounding=ROUND_HALF_UP,
        )
        unit_be = break_even.break_even_per_weaned_calf_cop

    estimated_revenue = simulated_unit_price_cop.multiply(output_qty).as_total()
    estimated_profit = (estimated_revenue - break_even.net_cost_cop).as_total()
    revenue_total = estimated_revenue.to_total_cop()
    if revenue_total <= Decimal("0.00"):
        estimated_margin_pct: Decimal | None = None
    else:
        estimated_margin_pct = (
            (estimated_profit.to_total_cop() / revenue_total) * Decimal("100")
        ).quantize(INTERNAL_PRECISION, rounding=ROUND_HALF_UP)

    return MarginSimulationResult(
        basis=basis,
        simulated_unit_price_cop=simulated_unit_price_cop,
        estimated_output_quantity=output_qty,
        output_unit=output_unit,
        estimated_revenue_cop=estimated_revenue,
        net_cost_cop=break_even.net_cost_cop,
        estimated_profit_cop=estimated_profit,
        estimated_margin_pct=estimated_margin_pct,
        unit_break_even_cop=unit_be,
    )
