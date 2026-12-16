from uuid import UUID

from src.modules.inventory.application.dtos import (
    InventoryItemDetailResult,
    to_item_snapshot,
    to_movement_snapshot,
)
from src.modules.inventory.domain.exceptions import InventoryItemNotFoundError
from src.modules.inventory.domain.ports import InventoryUnitOfWorkPort


class GetInventoryItemDetailUseCase:
    async def execute(
        self,
        uow: InventoryUnitOfWorkPort,
        item_id: UUID,
    ) -> InventoryItemDetailResult:
        async with uow:
            item = await uow.items.get_by_id(item_id)
            if item is None:
                raise InventoryItemNotFoundError(f"Inventory item '{item_id}' was not found")
            movements = await uow.movements.list_by_item_id(item_id)
        return InventoryItemDetailResult(
            item=to_item_snapshot(item),
            movements=[to_movement_snapshot(movement) for movement in movements],
        )
