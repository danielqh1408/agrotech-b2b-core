from uuid import uuid4

from src.modules.finance.application.dtos import (
    InventoryConsumedHandlingResult,
    to_expense_snapshot,
)
from src.modules.finance.domain.entities import LotExpense
from src.modules.finance.domain.exceptions import (
    DuplicateClientEventError,
    DuplicateSourceEventError,
)
from src.modules.finance.domain.ports import FinanceUnitOfWorkPort
from src.modules.finance.domain.value_objects import derive_inventory_consumption_client_event_id
from src.modules.inventory.contracts import InventoryConsumedV1
from src.shared.kernel.errors import InvariantViolationError


def _format_consumption_description(event: InventoryConsumedV1) -> str:
    base = (
        f"Inventory consumption: {event.item_name} "
        f"({event.quantity.value} {event.unit_of_measure})"
    )
    if event.notes:
        combined = f"{base} - {event.notes.strip()}"
        return combined[:2000]
    return base[:2000]


class HandleInventoryConsumedEventUseCase:
    async def execute(
        self,
        uow: FinanceUnitOfWorkPort,
        event: InventoryConsumedV1,
    ) -> InventoryConsumedHandlingResult:
        if event.organization_id != uow.organization_id:
            raise InvariantViolationError(
                "InventoryConsumedV1 organization_id does not match FinanceUnitOfWork"
            )

        derived_client_id = derive_inventory_consumption_client_event_id(event.event_id)

        async with uow:
            existing = await uow.expenses.get_by_source_event_id(event.event_id)
            if existing is not None:
                return InventoryConsumedHandlingResult(
                    expense=to_expense_snapshot(existing),
                    idempotent_replay=True,
                )

            existing_by_client = await uow.expenses.get_by_client_event_id(derived_client_id)
            if existing_by_client is not None:
                return InventoryConsumedHandlingResult(
                    expense=to_expense_snapshot(existing_by_client),
                    idempotent_replay=True,
                )

            expense = LotExpense.create_from_inventory_consumption(
                expense_id=uuid4(),
                organization_id=uow.organization_id,
                lot_id=event.target_lot_id,
                source_event_id=event.event_id,
                amount_cop=event.total_cost_cop,
                description=_format_consumption_description(event),
                incurred_on=event.movement_date,
                created_at=event.occurred_at,
            )
            try:
                persisted = await uow.expenses.add(expense)
            except (DuplicateSourceEventError, DuplicateClientEventError):
                reloaded = await uow.expenses.get_by_source_event_id(event.event_id)
                if reloaded is None:
                    reloaded = await uow.expenses.get_by_client_event_id(derived_client_id)
                if reloaded is not None:
                    return InventoryConsumedHandlingResult(
                        expense=to_expense_snapshot(reloaded),
                        idempotent_replay=True,
                    )
                raise

        return InventoryConsumedHandlingResult(
            expense=to_expense_snapshot(persisted),
            idempotent_replay=False,
        )
