from uuid import uuid4

from src.modules.inventory.application.dtos import (
    RecordInventoryAdjustmentCommand,
    RecordInventoryMovementResult,
    to_item_snapshot,
    to_movement_snapshot,
)
from src.modules.inventory.application.use_cases._replay import resolve_movement_replay
from src.modules.inventory.domain.enums import InventoryMovementType
from src.modules.inventory.domain.exceptions import (
    ConcurrencyConflictError,
    InventoryItemNotFoundError,
)
from src.modules.inventory.domain.ports import InventoryUnitOfWorkPort


class RecordInventoryAdjustmentUseCase:
    async def execute(
        self,
        uow: InventoryUnitOfWorkPort,
        command: RecordInventoryAdjustmentCommand,
    ) -> RecordInventoryMovementResult:
        async with uow:
            existing = await uow.movements.get_by_client_event_id(command.client_event_id)
            if existing is not None:
                return await resolve_movement_replay(
                    uow,
                    item_id=command.item_id,
                    expected_movement_type=InventoryMovementType.ADJUSTMENT,
                    existing_movement=existing,
                )

            item = await uow.items.get_by_id_for_update(command.item_id)
            if item is None:
                raise InventoryItemNotFoundError(
                    f"Inventory item '{command.item_id}' was not found"
                )

            existing_after_lock = await uow.movements.get_by_client_event_id(
                command.client_event_id
            )
            if existing_after_lock is not None:
                return await resolve_movement_replay(
                    uow,
                    item_id=command.item_id,
                    expected_movement_type=InventoryMovementType.ADJUSTMENT,
                    existing_movement=existing_after_lock,
                )

            if command.expected_version is not None and item.version != command.expected_version:
                raise ConcurrencyConflictError("Inventory item version conflict")

            updated_item, movement = item.record_adjustment(
                movement_id=uuid4(),
                client_event_id=command.client_event_id,
                quantity_delta=command.quantity_delta,
                occurred_at=command.occurred_at,
                unit_cost_cop=command.unit_cost_cop,
                notes=command.notes,
            )
            persisted_item = await uow.items.update_with_optimistic_lock(
                updated_item,
                expected_version=item.version,
            )
            persisted_movement = await uow.movements.add(movement)

        return RecordInventoryMovementResult(
            item=to_item_snapshot(persisted_item),
            movement=to_movement_snapshot(persisted_movement),
            idempotent_replay=False,
        )
