from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from src.modules.production.application.dtos import (
    TransferWeanedCalvesCommand,
    TransferWeanedCalvesResult,
    to_livestock_event_snapshot,
    to_lot_snapshot,
)
from src.modules.production.contracts.events import LotTransferredV1
from src.modules.production.domain.entities import LivestockEvent, ProductionLot
from src.modules.production.domain.enums import LivestockEventType, LotType
from src.modules.production.domain.exceptions import (
    DuplicateClientEventError,
    InsufficientAvailableHeadsError,
    InvalidTransferError,
    ProductionLotNotFoundError,
)
from src.modules.production.domain.ports import ProductionUnitOfWorkPort
from src.modules.production.domain.value_objects import derive_transfer_client_event_ids
from src.shared.kernel.errors import ConcurrencyConflictError
from src.shared.kernel.value_objects import WeightKg


class TransferWeanedCalvesUseCase:
    def _validate_command(self, command: TransferWeanedCalvesCommand) -> None:
        if command.source_lot_id == command.destination_lot_id:
            raise InvalidTransferError("source_lot_id and destination_lot_id must differ")
        if isinstance(command.head_count, bool) or not isinstance(command.head_count, int):
            raise TypeError("head_count must be an integer")
        if command.head_count <= 0:
            raise InvalidTransferError("Transfer head_count must be positive")
        if command.unit_value_cop.amount <= Decimal("0"):
            raise InvalidTransferError("Internal transfer unit_value_cop must be greater than 0")
        if command.avg_weight_kg is not None and command.avg_weight_kg.value <= Decimal("0"):
            raise InvalidTransferError("avg_weight_kg must be positive when provided")

    async def _find_existing_replay(
        self,
        uow: ProductionUnitOfWorkPort,
        command: TransferWeanedCalvesCommand,
        out_client_event_id: UUID,
        in_client_event_id: UUID,
    ) -> TransferWeanedCalvesResult | None:
        existing_out = await uow.events.get_by_client_event_id(out_client_event_id)
        existing_in = await uow.events.get_by_client_event_id(in_client_event_id)
        if existing_out is None and existing_in is None:
            return None
        if existing_out is None or existing_in is None:
            raise DuplicateClientEventError("Partial transfer client_event_id conflict")
        if (
            existing_out.lot_id != command.source_lot_id
            or existing_in.lot_id != command.destination_lot_id
        ):
            raise DuplicateClientEventError(
                "client_event_id was already used for a different transfer pair"
            )
        source_lot = await uow.lots.get_by_id(command.source_lot_id)
        destination_lot = await uow.lots.get_by_id(command.destination_lot_id)
        if source_lot is None or destination_lot is None:
            raise ProductionLotNotFoundError("Transfer source or destination lot was not found")
        return TransferWeanedCalvesResult(
            source_lot=to_lot_snapshot(source_lot),
            destination_lot=to_lot_snapshot(destination_lot),
            outbound_event=to_livestock_event_snapshot(existing_out),
            inbound_event=to_livestock_event_snapshot(existing_in),
            idempotent_replay=True,
        )

    async def execute(
        self,
        uow: ProductionUnitOfWorkPort,
        command: TransferWeanedCalvesCommand,
    ) -> TransferWeanedCalvesResult:
        self._validate_command(command)
        out_client_event_id, in_client_event_id = derive_transfer_client_event_ids(
            command.client_event_id
        )

        async with uow:
            replay = await self._find_existing_replay(
                uow,
                command,
                out_client_event_id,
                in_client_event_id,
            )
            if replay is not None:
                return replay

            first_id, second_id = sorted((command.source_lot_id, command.destination_lot_id))
            first_lot = await uow.lots.get_by_id_for_update(first_id)
            second_lot = await uow.lots.get_by_id_for_update(second_id)

            lots_by_id: dict[UUID, ProductionLot] = {}
            if first_lot is not None:
                lots_by_id[first_lot.id] = first_lot
            if second_lot is not None:
                lots_by_id[second_lot.id] = second_lot

            source_lot = lots_by_id.get(command.source_lot_id)
            if source_lot is None:
                raise ProductionLotNotFoundError(
                    f"Source lot '{command.source_lot_id}' was not found"
                )
            destination_lot = lots_by_id.get(command.destination_lot_id)
            if destination_lot is None:
                raise ProductionLotNotFoundError(
                    f"Destination lot '{command.destination_lot_id}' was not found"
                )

            replay_after_lock = await self._find_existing_replay(
                uow,
                command,
                out_client_event_id,
                in_client_event_id,
            )
            if replay_after_lock is not None:
                return replay_after_lock

            if (
                command.expected_source_version is not None
                and source_lot.version != command.expected_source_version
            ):
                raise ConcurrencyConflictError("Source production lot version conflict")
            if (
                command.expected_destination_version is not None
                and destination_lot.version != command.expected_destination_version
            ):
                raise ConcurrencyConflictError("Destination production lot version conflict")

            source_lot.ensure_active()
            destination_lot.ensure_active()

            if source_lot.lot_type != LotType.BREEDING:
                raise InvalidTransferError("Transfer source lot must be of type BREEDING")
            if destination_lot.lot_type != LotType.FATTENING:
                raise InvalidTransferError("Transfer destination lot must be of type FATTENING")
            if command.head_count > source_lot.available_quantity:
                raise InsufficientAvailableHeadsError(
                    "Transfer head_count exceeds source lot available_quantity"
                )

            if command.avg_weight_kg is not None:
                transferred_weight = WeightKg(
                    command.avg_weight_kg.value * Decimal(command.head_count)
                )
            elif (
                source_lot.current_head_count > 0
                and source_lot.current_total_weight_kg.value > Decimal("0")
            ):
                transferred_weight = WeightKg(
                    (source_lot.current_total_weight_kg.value * Decimal(command.head_count))
                    / Decimal(source_lot.current_head_count)
                )
            else:
                transferred_weight = WeightKg.zero()

            new_source_head_count = source_lot.current_head_count - command.head_count
            new_source_weight = (
                WeightKg.zero()
                if new_source_head_count == 0
                else WeightKg(
                    max(
                        Decimal("0.0000"),
                        source_lot.current_total_weight_kg.value - transferred_weight.value,
                    )
                )
            )
            new_destination_weight = destination_lot.current_total_weight_kg + transferred_weight

            updated_source = source_lot.apply_biological_delta(
                head_delta=-command.head_count,
                new_total_weight_kg=new_source_weight,
            )
            updated_destination = destination_lot.apply_biological_delta(
                head_delta=command.head_count,
                new_total_weight_kg=new_destination_weight,
            )

            persisted_source = await uow.lots.update_with_optimistic_lock(
                updated_source,
                expected_version=source_lot.version,
            )
            persisted_destination = await uow.lots.update_with_optimistic_lock(
                updated_destination,
                expected_version=destination_lot.version,
            )

            now = datetime.now(UTC)
            outbound_event = LivestockEvent(
                id=uuid4(),
                organization_id=uow.organization_id,
                lot_id=source_lot.id,
                client_event_id=out_client_event_id,
                event_type=LivestockEventType.INTERNAL_TRANSFER_OUT,
                head_delta=-command.head_count,
                weight_kg=command.avg_weight_kg,
                unit_cost_cop=command.unit_value_cop,
                related_lot_id=destination_lot.id,
                notes=command.notes,
                occurred_at=command.occurred_at,
                created_at=now,
            )
            inbound_event = LivestockEvent(
                id=uuid4(),
                organization_id=uow.organization_id,
                lot_id=destination_lot.id,
                client_event_id=in_client_event_id,
                event_type=LivestockEventType.INTERNAL_TRANSFER_IN,
                head_delta=command.head_count,
                weight_kg=command.avg_weight_kg,
                unit_cost_cop=command.unit_value_cop,
                related_lot_id=source_lot.id,
                notes=command.notes,
                occurred_at=command.occurred_at,
                created_at=now,
            )

            persisted_outbound = await uow.events.add(outbound_event)
            persisted_inbound = await uow.events.add(inbound_event)

            total_transfer_value = command.unit_value_cop.multiply(command.head_count)
            outbox_event = LotTransferredV1(
                event_id=uuid4(),
                organization_id=uow.organization_id,
                client_event_id=command.client_event_id,
                source_lot_id=persisted_source.id,
                destination_lot_id=persisted_destination.id,
                outbound_event_id=persisted_outbound.id,
                inbound_event_id=persisted_inbound.id,
                head_count=command.head_count,
                avg_weight_kg=command.avg_weight_kg,
                total_transferred_weight_kg=transferred_weight,
                unit_value_cop=command.unit_value_cop,
                total_transfer_value_cop=total_transfer_value,
                occurred_at=command.occurred_at,
            )
            await uow.outbox.stage(outbox_event.to_domain_event())

        return TransferWeanedCalvesResult(
            source_lot=to_lot_snapshot(persisted_source),
            destination_lot=to_lot_snapshot(persisted_destination),
            outbound_event=to_livestock_event_snapshot(persisted_outbound),
            inbound_event=to_livestock_event_snapshot(persisted_inbound),
            idempotent_replay=False,
        )
