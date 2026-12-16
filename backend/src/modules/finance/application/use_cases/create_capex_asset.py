from uuid import uuid4

from src.modules.finance.application.dtos import CreateCapexAssetCommand, to_capex_asset_snapshot
from src.modules.finance.contracts.dtos import CapexAssetSnapshot
from src.modules.finance.domain.entities import CapexAsset
from src.modules.finance.domain.exceptions import ClosedTargetLotError, TargetLotNotFoundError
from src.modules.finance.domain.ports import FinanceUnitOfWorkPort
from src.modules.production.contracts import ProductionQueryPort


class CreateCapexAssetUseCase:
    def __init__(self, production_query: ProductionQueryPort) -> None:
        self._production_query = production_query

    async def execute(
        self,
        uow: FinanceUnitOfWorkPort,
        command: CreateCapexAssetCommand,
    ) -> CapexAssetSnapshot:
        if command.target_lot_id is not None:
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

        asset = CapexAsset.create(
            asset_id=uuid4(),
            organization_id=uow.organization_id,
            name=command.name,
            initial_cost_cop=command.initial_cost_cop,
            useful_life_months=command.useful_life_months,
            start_date=command.start_date,
            allocation_method=command.allocation_method,
            target_lot_id=command.target_lot_id,
        )
        async with uow:
            persisted = await uow.capex_assets.add(asset)
        return to_capex_asset_snapshot(persisted)
