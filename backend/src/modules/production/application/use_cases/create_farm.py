from src.modules.production.application.dtos import CreateFarmCommand, to_farm_snapshot
from src.modules.production.contracts.dtos import FarmSnapshot
from src.modules.production.domain.entities import Farm
from src.modules.production.domain.ports import ProductionUnitOfWorkPort
from src.modules.production.domain.strategies import VerticalRegistry
from src.modules.production.domain.value_objects import DaneMunicipalityCode


class CreateFarmUseCase:
    def __init__(self, vertical_registry: VerticalRegistry) -> None:
        self._vertical_registry = vertical_registry

    async def execute(
        self,
        uow: ProductionUnitOfWorkPort,
        command: CreateFarmCommand,
    ) -> FarmSnapshot:
        self._vertical_registry.ensure_sector_supported(command.sector_type)
        dane_code = DaneMunicipalityCode(command.dane_municipality_code)
        farm = Farm.create(
            organization_id=uow.organization_id,
            name=command.name,
            sector_type=command.sector_type,
            dane_municipality_code=dane_code,
            total_area_hectares=command.total_area_hectares,
        )
        async with uow:
            persisted = await uow.farms.add(farm)
        return to_farm_snapshot(persisted)
