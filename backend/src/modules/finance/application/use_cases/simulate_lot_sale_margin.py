from src.modules.finance.application.dtos import SimulateLotSaleMarginCommand
from src.modules.finance.application.use_cases._evaluator import evaluate_lot_financials
from src.modules.finance.contracts.dtos import LotMarginSimulationSnapshot
from src.modules.finance.domain.margin_simulator import simulate_lot_sale_margin
from src.modules.finance.domain.ports import FinanceUnitOfWorkPort
from src.modules.production.contracts import ProductionQueryPort


class SimulateLotSaleMarginUseCase:
    def __init__(self, production_query: ProductionQueryPort) -> None:
        self._production_query = production_query

    async def execute(
        self,
        uow: FinanceUnitOfWorkPort,
        command: SimulateLotSaleMarginCommand,
    ) -> LotMarginSimulationSnapshot:
        evaluated = await evaluate_lot_financials(
            uow,
            self._production_query,
            lot_id=command.lot_id,
            as_of_date=command.as_of_date,
            target_sale_weight_kg=command.target_sale_weight_kg,
        )
        simulation = simulate_lot_sale_margin(
            lot_type=evaluated.lot_type,
            basis=command.basis,
            simulated_unit_price_cop=command.simulated_unit_price_cop,
            current_head_count=evaluated.lot.current_head_count,
            current_live_weight_kg=evaluated.lot.current_total_weight_kg,
            target_sale_weight_kg=command.target_sale_weight_kg,
            breakdown=evaluated.breakdown,
            break_even=evaluated.break_even,
        )
        return LotMarginSimulationSnapshot(
            organization_id=evaluated.lot.organization_id,
            lot_id=evaluated.lot.id,
            lot_type=evaluated.lot_type,
            as_of_date=evaluated.as_of_date,
            basis=simulation.basis,
            simulated_unit_price_cop=simulation.simulated_unit_price_cop,
            estimated_output_quantity=simulation.estimated_output_quantity,
            output_unit=simulation.output_unit,
            estimated_revenue_cop=simulation.estimated_revenue_cop,
            net_cost_cop=simulation.net_cost_cop,
            estimated_profit_cop=simulation.estimated_profit_cop,
            estimated_margin_pct=simulation.estimated_margin_pct,
            unit_break_even_cop=simulation.unit_break_even_cop,
        )
