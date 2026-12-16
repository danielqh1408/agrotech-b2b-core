from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol, runtime_checkable
from uuid import UUID

from src.modules.production.domain.enums import LotType, SectorType
from src.shared.kernel.errors import InvariantViolationError
from src.shared.kernel.value_objects import MoneyCOP, WeightKg


@dataclass(frozen=True, slots=True)
class VerticalKPIResult:
    sector_type: SectorType
    lot_id: UUID
    unit_break_even_cop: MoneyCOP
    biomass_break_even_cop: MoneyCOP | None
    metrics: dict[str, Decimal]


@runtime_checkable
class ProductionVerticalPort(Protocol):
    @property
    def sector_type(self) -> SectorType:
        ...

    def validate_lot_creation(self, lot_type: LotType, initial_head_count: int) -> None:
        ...

    def compute_lot_kpis(
        self,
        lot_id: UUID,
        cumulative_cost: MoneyCOP,
        current_head_count: int,
        total_weight_kg: WeightKg | None,
    ) -> VerticalKPIResult:
        ...


class ProductionVerticalFactory:
    def __init__(self) -> None:
        self._adapters: dict[SectorType, ProductionVerticalPort] = {}

    def register(self, adapter: ProductionVerticalPort) -> None:
        if not isinstance(adapter, ProductionVerticalPort):
            raise TypeError("adapter must satisfy ProductionVerticalPort")
        if adapter.sector_type in self._adapters:
            raise InvariantViolationError(
                f"Production vertical '{adapter.sector_type}' is already registered"
            )
        self._adapters[adapter.sector_type] = adapter

    def resolve(self, sector_type: SectorType) -> ProductionVerticalPort:
        adapter = self._adapters.get(sector_type)
        if adapter is None:
            raise InvariantViolationError(
                f"Unsupported production vertical: '{sector_type}'"
            )
        return adapter

    def supported_sectors(self) -> tuple[SectorType, ...]:
        return tuple(self._adapters.keys())
