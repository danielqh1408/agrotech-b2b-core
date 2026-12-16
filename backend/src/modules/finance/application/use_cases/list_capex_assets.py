from src.modules.finance.application.dtos import ListCapexAssetsQuery, to_capex_asset_snapshot
from src.modules.finance.contracts.dtos import CapexAssetSnapshot
from src.modules.finance.domain.ports import FinanceUnitOfWorkPort


class ListCapexAssetsUseCase:
    async def execute(
        self,
        uow: FinanceUnitOfWorkPort,
        query: ListCapexAssetsQuery | None = None,
    ) -> list[CapexAssetSnapshot]:
        resolved_query = query or ListCapexAssetsQuery()
        async with uow:
            assets = await uow.capex_assets.list_all(
                target_lot_id=resolved_query.target_lot_id,
            )
        return [to_capex_asset_snapshot(asset) for asset in assets]
