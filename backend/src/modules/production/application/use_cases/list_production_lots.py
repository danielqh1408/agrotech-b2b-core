from src.modules.production.application.dtos import (
    ListProductionLotsQuery,
    to_lot_snapshot,
)
from src.modules.production.contracts.dtos import LotSnapshot
from src.modules.production.domain.ports import ProductionUnitOfWorkPort


class ListProductionLotsUseCase:
    async def execute(
        self,
        uow: ProductionUnitOfWorkPort,
        query: ListProductionLotsQuery | None = None,
    ) -> list[LotSnapshot]:
        resolved_query = query or ListProductionLotsQuery()
        async with uow:
            lots = await uow.lots.list_filtered(
                farm_id=resolved_query.farm_id,
                lot_type=resolved_query.lot_type,
                status=resolved_query.status,
            )
        return [to_lot_snapshot(lot) for lot in lots]
