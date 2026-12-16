from src.modules.production.application.dtos import (
    ReleaseLotOfferCommand,
    to_lot_snapshot,
)
from src.modules.production.contracts.dtos import LotSnapshot
from src.modules.production.domain.exceptions import ProductionLotNotFoundError
from src.modules.production.domain.ports import ProductionUnitOfWorkPort
from src.shared.kernel.errors import ConcurrencyConflictError


class ReleaseLotOfferUseCase:
    async def execute(
        self,
        uow: ProductionUnitOfWorkPort,
        command: ReleaseLotOfferCommand,
    ) -> LotSnapshot:
        async with uow:
            lot = await uow.lots.get_by_id_for_update(command.lot_id)
            if lot is None:
                raise ProductionLotNotFoundError(
                    f"Production lot '{command.lot_id}' was not found"
                )
            if command.expected_version is not None and lot.version != command.expected_version:
                raise ConcurrencyConflictError("Production lot version conflict")
            released_lot = lot.release_offer(command.head_count)
            persisted = await uow.lots.update_with_optimistic_lock(
                released_lot,
                expected_version=lot.version,
            )
        return to_lot_snapshot(persisted)
