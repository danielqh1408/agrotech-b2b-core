from src.modules.production.application.dtos import (
    CloseProductionLotCommand,
    to_lot_snapshot,
)
from src.modules.production.contracts.dtos import LotSnapshot
from src.modules.production.domain.exceptions import ProductionLotNotFoundError
from src.modules.production.domain.ports import ProductionUnitOfWorkPort
from src.shared.kernel.errors import ConcurrencyConflictError


class CloseProductionLotUseCase:
    async def execute(
        self,
        uow: ProductionUnitOfWorkPort,
        command: CloseProductionLotCommand,
    ) -> LotSnapshot:
        async with uow:
            lot = await uow.lots.get_by_id_for_update(command.lot_id)
            if lot is None:
                raise ProductionLotNotFoundError(
                    f"Production lot '{command.lot_id}' was not found"
                )
            if command.expected_version is not None and lot.version != command.expected_version:
                raise ConcurrencyConflictError("Production lot version conflict")
            closed_lot = lot.close(command.closed_at)
            persisted = await uow.lots.update_with_optimistic_lock(
                closed_lot,
                expected_version=lot.version,
            )
        return to_lot_snapshot(persisted)
