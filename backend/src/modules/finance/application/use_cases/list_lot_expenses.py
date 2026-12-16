from src.modules.finance.application.dtos import ListLotExpensesQuery, to_expense_snapshot
from src.modules.finance.contracts.dtos import LotExpenseSnapshot
from src.modules.finance.domain.exceptions import TargetLotNotFoundError
from src.modules.finance.domain.ports import FinanceUnitOfWorkPort
from src.modules.production.contracts import ProductionQueryPort


class ListLotExpensesUseCase:
    def __init__(self, production_query: ProductionQueryPort) -> None:
        self._production_query = production_query

    async def execute(
        self,
        uow: FinanceUnitOfWorkPort,
        query: ListLotExpensesQuery,
    ) -> list[LotExpenseSnapshot]:
        lot = await self._production_query.get_lot(uow.organization_id, query.lot_id)
        if lot is None:
            raise TargetLotNotFoundError(f"Production lot '{query.lot_id}' was not found")

        async with uow:
            expenses = await uow.expenses.list_by_lot_id(
                query.lot_id,
                category=query.category,
                from_date=query.from_date,
                to_date=query.to_date,
            )
        return [to_expense_snapshot(item) for item in expenses]
