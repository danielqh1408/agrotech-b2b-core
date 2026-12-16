from uuid import UUID

from src.modules.production.application.dtos import (
    ProductionLotDetailResult,
    to_livestock_event_snapshot,
    to_lot_snapshot,
)
from src.modules.production.domain.exceptions import ProductionLotNotFoundError
from src.modules.production.domain.ports import ProductionUnitOfWorkPort


class GetProductionLotDetailUseCase:
    async def execute(
        self,
        uow: ProductionUnitOfWorkPort,
        lot_id: UUID,
    ) -> ProductionLotDetailResult:
        async with uow:
            lot = await uow.lots.get_by_id(lot_id)
            if lot is None:
                raise ProductionLotNotFoundError(f"Production lot '{lot_id}' was not found")
            events = await uow.events.list_by_lot_id(lot_id)
        return ProductionLotDetailResult(
            lot=to_lot_snapshot(lot),
            events=[to_livestock_event_snapshot(event) for event in events],
        )
