from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from types import TracebackType
from typing import Protocol, runtime_checkable
from uuid import UUID

from src.modules.production.domain.entities import Farm, LivestockEvent, ProductionLot
from src.modules.production.domain.enums import (
    LivestockEventType,
    LotStatus,
    LotType,
    SectorType,
)
from src.shared.kernel.events import DomainEvent
from src.shared.kernel.value_objects import MoneyCOP, WeightKg


@dataclass(frozen=True, slots=True)
class VerticalKPIResult:
    sector_type: SectorType
    lot_type: LotType
    lot_id: UUID
    unit_break_even_cop: MoneyCOP
    biomass_break_even_cop: MoneyCOP | None
    metrics: dict[str, Decimal]


@runtime_checkable
class ProductionVerticalPort(Protocol):
    @property
    def sector_type(self) -> SectorType:
        ...

    @property
    def lot_type(self) -> LotType:
        ...

    @property
    def allowed_event_types(self) -> frozenset[LivestockEventType]:
        ...

    def validate_lot_creation(
        self,
        initial_head_count: int,
        initial_total_weight_kg: WeightKg,
    ) -> None:
        ...

    def apply_event(
        self,
        lot: ProductionLot,
        *,
        event_id: UUID,
        client_event_id: UUID,
        event_type: LivestockEventType,
        head_count: int,
        weight_kg: WeightKg | None,
        unit_cost_cop: MoneyCOP | None,
        occurred_at: datetime,
        notes: str | None = None,
        created_at: datetime | None = None,
    ) -> tuple[ProductionLot, LivestockEvent]:
        ...

    def compute_lot_kpis(
        self,
        lot_id: UUID,
        cumulative_cost: MoneyCOP,
        current_head_count: int,
        total_weight_kg: WeightKg | None,
        *,
        weaned_head_count: int | None = None,
    ) -> VerticalKPIResult:
        ...


@runtime_checkable
class FarmRepositoryPort(Protocol):
    async def add(self, farm: Farm) -> Farm:
        ...

    async def get_by_id(self, farm_id: UUID) -> Farm | None:
        ...

    async def list_all(self) -> list[Farm]:
        ...


@runtime_checkable
class ProductionLotRepositoryPort(Protocol):
    async def add(self, lot: ProductionLot) -> ProductionLot:
        ...

    async def get_by_id(self, lot_id: UUID) -> ProductionLot | None:
        ...

    async def get_by_id_for_update(self, lot_id: UUID) -> ProductionLot | None:
        ...

    async def exists_by_code(self, code: str) -> bool:
        ...

    async def list_filtered(
        self,
        *,
        farm_id: UUID | None = None,
        lot_type: LotType | None = None,
        status: LotStatus | None = None,
    ) -> list[ProductionLot]:
        ...

    async def update_with_optimistic_lock(
        self,
        lot: ProductionLot,
        *,
        expected_version: int,
    ) -> ProductionLot:
        ...


@runtime_checkable
class LivestockEventRepositoryPort(Protocol):
    async def add(self, event: LivestockEvent) -> LivestockEvent:
        ...

    async def get_by_client_event_id(
        self,
        client_event_id: UUID,
    ) -> LivestockEvent | None:
        ...

    async def list_by_lot_id(self, lot_id: UUID) -> list[LivestockEvent]:
        ...


@runtime_checkable
class ProductionOutboxPort(Protocol):
    async def stage(self, event: DomainEvent) -> None:
        ...


@runtime_checkable
class ProductionUnitOfWorkPort(Protocol):
    @property
    def organization_id(self) -> UUID:
        ...

    @property
    def farms(self) -> FarmRepositoryPort:
        ...

    @property
    def lots(self) -> ProductionLotRepositoryPort:
        ...

    @property
    def events(self) -> LivestockEventRepositoryPort:
        ...

    @property
    def outbox(self) -> ProductionOutboxPort:
        ...

    async def __aenter__(self) -> "ProductionUnitOfWorkPort":
        ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        ...
