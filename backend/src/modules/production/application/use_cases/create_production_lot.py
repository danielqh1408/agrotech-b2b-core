from decimal import Decimal

from src.modules.production.application.dtos import (
    CreateProductionLotCommand,
    to_lot_snapshot,
)
from src.modules.production.contracts.dtos import LotSnapshot
from src.modules.production.domain.entities import ProductionLot
from src.modules.production.domain.exceptions import (
    DuplicateLotCodeError,
    FarmNotFoundError,
    InvalidProductionFieldError,
)
from src.modules.production.domain.ports import ProductionUnitOfWorkPort
from src.modules.production.domain.strategies import VerticalRegistry
from src.shared.kernel.value_objects import WeightKg


class CreateProductionLotUseCase:
    def __init__(self, vertical_registry: VerticalRegistry) -> None:
        self._vertical_registry = vertical_registry

    async def execute(
        self,
        uow: ProductionUnitOfWorkPort,
        command: CreateProductionLotCommand,
    ) -> LotSnapshot:
        clean_code = command.code.strip()
        if not clean_code:
            raise InvalidProductionFieldError("code must not be empty")
        if (
            command.initial_head_count == 0
            and command.initial_avg_weight_kg is not None
            and command.initial_avg_weight_kg.value > Decimal("0")
        ):
            raise InvalidProductionFieldError(
                "initial_avg_weight_kg cannot be positive when initial_head_count is 0"
            )
        if (
            command.initial_avg_weight_kg is not None
            and command.initial_avg_weight_kg.value < Decimal("0")
        ):
            raise InvalidProductionFieldError("initial_avg_weight_kg must be non-negative")

        initial_total_weight = (
            WeightKg(command.initial_avg_weight_kg.value * Decimal(command.initial_head_count))
            if command.initial_avg_weight_kg is not None and command.initial_head_count > 0
            else WeightKg.zero()
        )

        async with uow:
            farm = await uow.farms.get_by_id(command.farm_id)
            if farm is None:
                raise FarmNotFoundError(f"Farm '{command.farm_id}' was not found")

            strategy = self._vertical_registry.resolve(farm.sector_type, command.lot_type)
            strategy.validate_lot_creation(command.initial_head_count, initial_total_weight)

            if await uow.lots.exists_by_code(clean_code):
                raise DuplicateLotCodeError(
                    f"Production lot code '{clean_code}' already exists in this organization"
                )

            lot = ProductionLot.create(
                organization_id=uow.organization_id,
                farm_id=farm.id,
                code=clean_code,
                lot_type=command.lot_type,
                initial_head_count=command.initial_head_count,
                initial_total_weight_kg=initial_total_weight,
            )
            persisted = await uow.lots.add(lot)
        return to_lot_snapshot(persisted)
