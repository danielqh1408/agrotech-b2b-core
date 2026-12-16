from uuid import uuid4

from src.modules.production.application.dtos import (
    RecordLivestockEventCommand,
    RecordLivestockEventResult,
    to_livestock_event_snapshot,
    to_lot_snapshot,
)
from src.modules.production.contracts.events import LivestockEventRecordedV1
from src.modules.production.domain.entities import LivestockEvent, ProductionLot
from src.modules.production.domain.exceptions import (
    DuplicateClientEventError,
    FarmNotFoundError,
    ProductionLotNotFoundError,
)
from src.modules.production.domain.ports import ProductionUnitOfWorkPort
from src.modules.production.domain.strategies import VerticalRegistry
from src.shared.kernel.errors import ConcurrencyConflictError


class RecordLivestockEventUseCase:
    def __init__(self, vertical_registry: VerticalRegistry) -> None:
        self._vertical_registry = vertical_registry

    async def _resolve_existing_replay(
        self,
        uow: ProductionUnitOfWorkPort,
        command: RecordLivestockEventCommand,
        existing_event: LivestockEvent,
    ) -> RecordLivestockEventResult:
        if existing_event.lot_id != command.lot_id:
            raise DuplicateClientEventError(
                "client_event_id was already recorded for a different lot"
            )
        lot = await uow.lots.get_by_id(command.lot_id)
        if lot is None:
            raise ProductionLotNotFoundError(f"Production lot '{command.lot_id}' was not found")
        return RecordLivestockEventResult(
            lot=to_lot_snapshot(lot),
            event=to_livestock_event_snapshot(existing_event),
            idempotent_replay=True,
        )

    async def execute(
        self,
        uow: ProductionUnitOfWorkPort,
        command: RecordLivestockEventCommand,
    ) -> RecordLivestockEventResult:
        async with uow:
            existing_event = await uow.events.get_by_client_event_id(command.client_event_id)
            if existing_event is not None:
                return await self._resolve_existing_replay(uow, command, existing_event)

            lot: ProductionLot | None = await uow.lots.get_by_id_for_update(command.lot_id)
            if lot is None:
                raise ProductionLotNotFoundError(
                    f"Production lot '{command.lot_id}' was not found"
                )

            existing_after_lock = await uow.events.get_by_client_event_id(command.client_event_id)
            if existing_after_lock is not None:
                return await self._resolve_existing_replay(uow, command, existing_after_lock)

            if command.expected_version is not None and lot.version != command.expected_version:
                raise ConcurrencyConflictError("Production lot version conflict")

            farm = await uow.farms.get_by_id(lot.farm_id)
            if farm is None:
                raise FarmNotFoundError(f"Farm '{lot.farm_id}' was not found")

            strategy = self._vertical_registry.resolve(farm.sector_type, lot.lot_type)
            updated_lot, new_event = strategy.apply_event(
                lot,
                event_id=uuid4(),
                client_event_id=command.client_event_id,
                event_type=command.event_type,
                head_count=command.head_count,
                weight_kg=command.weight_kg,
                unit_cost_cop=command.unit_cost_cop,
                occurred_at=command.occurred_at,
                notes=command.notes,
            )
            persisted_lot = await uow.lots.update_with_optimistic_lock(
                updated_lot,
                expected_version=lot.version,
            )
            persisted_event = await uow.events.add(new_event)

            outbox_event = LivestockEventRecordedV1(
                event_id=uuid4(),
                organization_id=uow.organization_id,
                lot_id=persisted_lot.id,
                client_event_id=persisted_event.client_event_id,
                livestock_event_id=persisted_event.id,
                event_type=persisted_event.event_type,
                head_delta=persisted_event.head_delta,
                weight_kg=persisted_event.weight_kg,
                unit_cost_cop=persisted_event.unit_cost_cop,
                current_head_count=persisted_lot.current_head_count,
                available_quantity=persisted_lot.available_quantity,
                current_total_weight_kg=persisted_lot.current_total_weight_kg,
                occurred_at=persisted_event.occurred_at,
            )
            await uow.outbox.stage(outbox_event.to_domain_event())

        return RecordLivestockEventResult(
            lot=to_lot_snapshot(persisted_lot),
            event=to_livestock_event_snapshot(persisted_event),
            idempotent_replay=False,
        )
