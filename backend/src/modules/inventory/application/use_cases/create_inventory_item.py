from uuid import uuid4

from src.modules.inventory.application.dtos import (
    CreateInventoryItemCommand,
    to_item_snapshot,
)
from src.modules.inventory.contracts.dtos import InventoryItemSnapshot
from src.modules.inventory.domain.entities import InventoryItem
from src.modules.inventory.domain.exceptions import DuplicateInventoryItemError
from src.modules.inventory.domain.ports import InventoryUnitOfWorkPort
from src.modules.inventory.domain.value_objects import UnitOfMeasure, normalize_sku


class CreateInventoryItemUseCase:
    async def execute(
        self,
        uow: InventoryUnitOfWorkPort,
        command: CreateInventoryItemCommand,
    ) -> InventoryItemSnapshot:
        normalized_sku = normalize_sku(command.sku)
        unit = UnitOfMeasure(command.unit_of_measure)

        async with uow:
            if await uow.items.exists_by_sku(normalized_sku):
                raise DuplicateInventoryItemError(
                    f"Inventory item SKU '{normalized_sku}' already exists in this organization"
                )
            item = InventoryItem.create(
                item_id=uuid4(),
                organization_id=uow.organization_id,
                sku=normalized_sku,
                name=command.name,
                unit_of_measure=unit,
                min_stock_alert=command.min_stock_alert,
            )
            persisted = await uow.items.add(item)

        return to_item_snapshot(persisted)
