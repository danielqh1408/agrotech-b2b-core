from typing import Protocol
from uuid import UUID

from src.modules.inventory.contracts.dtos import InventoryItemBalanceDTO


class InventoryItemRepositoryPort(Protocol):
    async def get_item_balance(
        self,
        organization_id: UUID,
        item_id: UUID,
    ) -> InventoryItemBalanceDTO | None:
        ...
