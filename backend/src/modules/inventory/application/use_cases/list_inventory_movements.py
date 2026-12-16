from uuid import UUID

from src.modules.inventory.application.dtos import to_movement_snapshot
from src.modules.inventory.contracts.dtos import InventoryMovementSnapshot
from src.modules.inventory.domain.exceptions import InventoryItemNotFoundError
from src.modules.inventory.domain.ports import InventoryUnitOfWorkPort


class ListInventoryMovementsUseCase:
    async def execute(
        self,
        uow: InventoryUnitOfWorkPort,
        item_id: UUID,
    ) -> list[InventoryMovementSnapshot]:
        async with uow:
            item = await uow.items.get_by_id(item_id)
            if item is None:
                raise InventoryItemNotFoundError(f"Inventory item '{item_id}' was not found")
            movements = await uow.movements.list_by_item_id(item_id)
        return [to_movement_snapshot(movement) for movement in movements]
