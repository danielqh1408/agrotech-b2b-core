from uuid import uuid4

from src.modules.inventory.application.dtos import (
    RecordInventoryConsumptionCommand,
    RecordInventoryMovementResult,
    to_item_snapshot,
    to_movement_snapshot,
)
from src.modules.inventory.application.use_cases._replay import resolve_movement_replay
from src.modules.inventory.contracts.events import InventoryConsumedV1
from src.modules.inventory.domain.enums import InventoryMovementType
from src.modules.inventory.domain.exceptions import (
    ClosedTargetLotError,
    ConcurrencyConflictError,
    InventoryItemNotFoundError,
    TargetLotNotFoundError,
)
from src.modules.inventory.domain.ports import InventoryUnitOfWorkPort
from src.modules.production.contracts import ProductionQueryPort


class RecordInventoryConsumptionUseCase:
    def __init__(self, production_query: ProductionQueryPort) -> None:
        self._production_query = production_query

    async def execute(
        self,
        uow: InventoryUnitOfWorkPort,
        command: RecordInventoryConsumptionCommand,
    ) -> RecordInventoryMovementResult:
        async with uow:
            existing = await uow.movements.get_by_client_event_id(command.client_event_id)
            if existing is not None:
                return await resolve_movement_replay(
                    uow,
                    item_id=command.item_id,
                    expected_movement_type=InventoryMovementType.CONSUMPTION,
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
                    expected_movement_type=InventoryMovementType.CONSUMPTION,
                    existing_movement=existing_after_lock,
                )

            if command.expected_version is not None and item.version != command.expected_version:
                raise ConcurrencyConflictError("Inventory item version conflict")

            lot = await self._production_query.get_lot(
                uow.organization_id,
                command.target_lot_id,
            )
            if lot is None:
                raise TargetLotNotFoundError(
                    f"Production lot '{command.target_lot_id}' was not found"
                )
            if lot.status.value != "ACTIVE":
                raise ClosedTargetLotError(
                    f"Production lot '{command.target_lot_id}' is closed"
                )

            updated_item, movement = item.record_consumption(
                movement_id=uuid4(),
                client_event_id=command.client_event_id,
                quantity=command.quantity,
                target_lot_id=command.target_lot_id,
                occurred_at=command.occurred_at,
                notes=command.notes,
            )
            persisted_item = await uow.items.update_with_optimistic_lock(
                updated_item,
                expected_version=item.version,
            )
            persisted_movement = await uow.movements.add(movement)

            outbox_event = InventoryConsumedV1(
                event_id=uuid4(),
                movement_id=persisted_movement.id,
                organization_id=uow.organization_id,
                farm_id=lot.farm_id,
                item_id=persisted_item.id,
                item_name=persisted_item.name,
                unit_of_measure=persisted_item.unit_of_measure.value,
                target_lot_id=command.target_lot_id,
                movement_date=persisted_movement.occurred_at.date(),
                occurred_at=persisted_movement.occurred_at,
                quantity=persisted_movement.quantity,
                unit_cost_cop=persisted_movement.unit_cost_cop,
                total_cost_cop=persisted_movement.total_cost_cop,
                client_event_id=persisted_movement.client_event_id,
                notes=persisted_movement.notes,
            )
            await uow.outbox.stage(outbox_event.to_domain_event())

        return RecordInventoryMovementResult(
            item=to_item_snapshot(persisted_item),
            movement=to_movement_snapshot(persisted_movement),
            idempotent_replay=False,
        )
