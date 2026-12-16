from typing import Protocol, runtime_checkable
from uuid import UUID

from src.modules.inventory.contracts.dtos import (
    InventoryItemSnapshot,
    InventoryMovementSnapshot,
)


@runtime_checkable
class InventoryQueryPort(Protocol):
    async def get_item(
        self,
        organization_id: UUID,
        item_id: UUID,
    ) -> InventoryItemSnapshot | None:
        ...

    async def list_items(
        self,
        organization_id: UUID,
        *,
        low_stock_only: bool = False,
    ) -> list[InventoryItemSnapshot]:
        ...

    async def list_item_movements(
        self,
        organization_id: UUID,
        item_id: UUID,
    ) -> list[InventoryMovementSnapshot]:
        ...
