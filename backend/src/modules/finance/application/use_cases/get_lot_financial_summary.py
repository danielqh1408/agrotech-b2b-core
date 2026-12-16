from src.modules.finance.application.dtos import GetLotFinancialSummaryQuery
from src.modules.finance.application.use_cases._evaluator import evaluate_lot_financials
from src.modules.finance.contracts.dtos import LotFinancialSummarySnapshot
from src.modules.finance.domain.ports import FinanceUnitOfWorkPort
from src.modules.production.contracts import ProductionQueryPort


class GetLotFinancialSummaryUseCase:
    def __init__(self, production_query: ProductionQueryPort) -> None:
        self._production_query = production_query

    async def execute(
        self,
        uow: FinanceUnitOfWorkPort,
        query: GetLotFinancialSummaryQuery,
    ) -> LotFinancialSummarySnapshot:
        evaluated = await evaluate_lot_financials(
            uow,
            self._production_query,
            lot_id=query.lot_id,
            as_of_date=query.as_of_date,
            target_sale_weight_kg=query.target_sale_weight_kg,
        )
        return LotFinancialSummarySnapshot(
            organization_id=evaluated.lot.organization_id,
            lot_id=evaluated.lot.id,
            lot_code=evaluated.lot.code,
            lot_type=evaluated.lot_type,
            as_of_date=evaluated.as_of_date,
            current_head_count=evaluated.lot.current_head_count,
            current_live_weight_kg=evaluated.lot.current_total_weight_kg,
            target_sale_weight_kg=query.target_sale_weight_kg,
            acquisition_and_transfer_in_cost_cop=(
                evaluated.breakdown.acquisition_and_transfer_in_cost_cop
            ),
            direct_expenses_non_inventory_cop=(
                evaluated.breakdown.direct_expenses_non_inventory_cop
            ),
            inventory_consumption_expenses_cop=(
                evaluated.breakdown.inventory_consumption_expenses_cop
            ),
            capex_amortization_cop=evaluated.breakdown.capex_amortization_cop,
            total_cost_cop=evaluated.breakdown.total_cost_cop,
            expenses_by_category_cop=evaluated.breakdown.expenses_by_category_cop,
            total_labor_hours=evaluated.breakdown.total_labor_hours,
            partial_sales_revenue_cop=evaluated.breakdown.partial_sales_revenue_cop,
            cull_sales_revenue_cop=evaluated.breakdown.cull_sales_revenue_cop,
            net_cost_cop=evaluated.break_even.net_cost_cop,
            net_remaining_cost_cop=evaluated.break_even.net_remaining_cost_cop,
            realized_profit_cop=evaluated.break_even.realized_profit_cop,
            current_break_even_per_kg_cop=(
                evaluated.break_even.current_break_even_per_kg_cop
            ),
            projected_break_even_per_kg_cop=(
                evaluated.break_even.projected_break_even_per_kg_cop
            ),
            weaned_calves_count=evaluated.breakdown.weaned_calves_count,
            break_even_per_weaned_calf_cop=(
                evaluated.break_even.break_even_per_weaned_calf_cop
            ),
            total_dead_heads=evaluated.mortality.total_dead_heads,
            direct_mortality_loss_cop=evaluated.mortality.direct_mortality_loss_cop,
            hypothetical_break_even_without_deaths_cop=(
                evaluated.mortality.hypothetical_break_even_without_deaths_cop
            ),
            break_even_delta_due_to_mortality_cop=(
                evaluated.mortality.break_even_delta_due_to_mortality_cop
            ),
        )
