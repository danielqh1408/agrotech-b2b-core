from src.modules.inventory.application.dtos import (
    ListInventoryItemsQuery,
    to_item_snapshot,
)
from src.modules.inventory.contracts.dtos import InventoryItemSnapshot
from src.modules.inventory.domain.ports import InventoryUnitOfWorkPort


class ListInventoryItemsUseCase:
    async def execute(
        self,
        uow: InventoryUnitOfWorkPort,
        query: ListInventoryItemsQuery | None = None,
    ) -> list[InventoryItemSnapshot]:
        resolved = query or ListInventoryItemsQuery()
        async with uow:
            items = await uow.items.list_all(low_stock_only=resolved.low_stock_only)
        return [to_item_snapshot(item) for item in items]
