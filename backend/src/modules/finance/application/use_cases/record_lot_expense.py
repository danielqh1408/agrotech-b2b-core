from uuid import uuid4

from src.modules.finance.application.dtos import (
    RecordLotExpenseCommand,
    RecordLotExpenseResult,
    to_expense_snapshot,
)
from src.modules.finance.domain.entities import LotExpense
from src.modules.finance.domain.enums import ExpenseCategory
from src.modules.finance.domain.exceptions import (
    ClosedTargetLotError,
    DuplicateClientEventError,
    ReservedExpenseCategoryError,
    TargetLotNotFoundError,
)
from src.modules.finance.domain.ports import FinanceUnitOfWorkPort
from src.modules.production.contracts import ProductionQueryPort


class RecordLotExpenseUseCase:
    def __init__(self, production_query: ProductionQueryPort) -> None:
        self._production_query = production_query

    async def execute(
        self,
        uow: FinanceUnitOfWorkPort,
        command: RecordLotExpenseCommand,
    ) -> RecordLotExpenseResult:
        if command.category == ExpenseCategory.INVENTORY_CONSUMPTION:
            raise ReservedExpenseCategoryError(
                "INVENTORY_CONSUMPTION is reserved exclusively for inventory outbox events"
            )

        async with uow:
            existing = await uow.expenses.get_by_client_event_id(command.client_event_id)
            if existing is not None:
                if (
                    existing.lot_id != command.lot_id
                    or existing.category == ExpenseCategory.INVENTORY_CONSUMPTION
                ):
                    raise DuplicateClientEventError(
                        "client_event_id was already recorded for a different expense"
                    )
                return RecordLotExpenseResult(
                    expense=to_expense_snapshot(existing),
                    idempotent_replay=True,
                )

            lot = await self._production_query.get_lot(
                uow.organization_id,
                command.lot_id,
            )
            if lot is None:
                raise TargetLotNotFoundError(
                    f"Production lot '{command.lot_id}' was not found"
                )
            if lot.status.value != "ACTIVE":
                raise ClosedTargetLotError(
                    f"Production lot '{command.lot_id}' is closed"
                )

            expense = LotExpense.create_direct(
                expense_id=uuid4(),
                organization_id=uow.organization_id,
                lot_id=command.lot_id,
                client_event_id=command.client_event_id,
                category=command.category,
                amount_cop=command.amount_cop,
                labor_hours=command.labor_hours,
                description=command.description,
                incurred_on=command.incurred_on,
            )
            persisted = await uow.expenses.add(expense)

        return RecordLotExpenseResult(
            expense=to_expense_snapshot(persisted),
            idempotent_replay=False,
        )
