from src.modules.production.application.dtos import to_farm_snapshot
from src.modules.production.contracts.dtos import FarmSnapshot
from src.modules.production.domain.ports import ProductionUnitOfWorkPort


class ListFarmsUseCase:
    async def execute(self, uow: ProductionUnitOfWorkPort) -> list[FarmSnapshot]:
        async with uow:
            farms = await uow.farms.list_all()
        return [to_farm_snapshot(farm) for farm in farms]
