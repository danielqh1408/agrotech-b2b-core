from uuid import UUID

from src.modules.inventory.application.dtos import (
    RecordInventoryMovementResult,
    to_item_snapshot,
    to_movement_snapshot,
)
from src.modules.inventory.domain.entities import InventoryMovement
from src.modules.inventory.domain.enums import InventoryMovementType
from src.modules.inventory.domain.exceptions import (
    DuplicateClientEventError,
    InventoryItemNotFoundError,
)
from src.modules.inventory.domain.ports import InventoryUnitOfWorkPort


async def resolve_movement_replay(
    uow: InventoryUnitOfWorkPort,
    *,
    item_id: UUID,
    expected_movement_type: InventoryMovementType,
    existing_movement: InventoryMovement,
) -> RecordInventoryMovementResult:
    if existing_movement.item_id != item_id:
        raise DuplicateClientEventError(
            "client_event_id was already recorded for a different inventory item"
        )
    if existing_movement.movement_type != expected_movement_type:
        raise DuplicateClientEventError(
            "client_event_id was already recorded with a different movement_type"
        )
    item = await uow.items.get_by_id(item_id)
    if item is None:
        raise InventoryItemNotFoundError(f"Inventory item '{item_id}' was not found")
    return RecordInventoryMovementResult(
        item=to_item_snapshot(item),
        movement=to_movement_snapshot(existing_movement),
        idempotent_replay=True,
    )
