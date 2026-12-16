from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from src.modules.production.contracts.dtos import (
    FarmSnapshot,
    LivestockEventSnapshot,
    LotSnapshot,
)
from src.modules.production.domain.entities import Farm, LivestockEvent, ProductionLot
from src.modules.production.domain.enums import LivestockEventType, LotStatus, LotType, SectorType
from src.shared.kernel.value_objects import MoneyCOP, WeightKg


@dataclass(frozen=True, slots=True)
class CreateFarmCommand:
    name: str
    sector_type: SectorType
    dane_municipality_code: str
    total_area_hectares: Decimal | int | str


@dataclass(frozen=True, slots=True)
class CreateProductionLotCommand:
    farm_id: UUID
    code: str
    lot_type: LotType
    initial_head_count: int = 0
    initial_avg_weight_kg: WeightKg | None = None


@dataclass(frozen=True, slots=True)
class ListProductionLotsQuery:
    farm_id: UUID | None = None
    lot_type: LotType | None = None
    status: LotStatus | None = None


@dataclass(frozen=True, slots=True)
class ProductionLotDetailResult:
    lot: LotSnapshot
    events: list[LivestockEventSnapshot]


@dataclass(frozen=True, slots=True)
class RecordLivestockEventCommand:
    lot_id: UUID
    client_event_id: UUID
    event_type: LivestockEventType
    head_count: int
    weight_kg: WeightKg | None
    unit_cost_cop: MoneyCOP | None
    occurred_at: datetime
    notes: str | None = None
    expected_version: int | None = None


@dataclass(frozen=True, slots=True)
class RecordLivestockEventResult:
    lot: LotSnapshot
    event: LivestockEventSnapshot
    idempotent_replay: bool


@dataclass(frozen=True, slots=True)
class TransferWeanedCalvesCommand:
    client_event_id: UUID
    source_lot_id: UUID
    destination_lot_id: UUID
    head_count: int
    unit_value_cop: MoneyCOP
    occurred_at: datetime
    avg_weight_kg: WeightKg | None = None
    notes: str | None = None
    expected_source_version: int | None = None
    expected_destination_version: int | None = None


@dataclass(frozen=True, slots=True)
class TransferWeanedCalvesResult:
    source_lot: LotSnapshot
    destination_lot: LotSnapshot
    outbound_event: LivestockEventSnapshot
    inbound_event: LivestockEventSnapshot
    idempotent_replay: bool


@dataclass(frozen=True, slots=True)
class CloseProductionLotCommand:
    lot_id: UUID
    closed_at: datetime | None = None
    expected_version: int | None = None


@dataclass(frozen=True, slots=True)
class ReserveLotOfferCommand:
    lot_id: UUID
    head_count: int
    expected_version: int | None = None


@dataclass(frozen=True, slots=True)
class ReleaseLotOfferCommand:
    lot_id: UUID
    head_count: int
    expected_version: int | None = None


def to_farm_snapshot(farm: Farm) -> FarmSnapshot:
    return FarmSnapshot(
        id=farm.id,
        organization_id=farm.organization_id,
        name=farm.name,
        sector_type=farm.sector_type,
        dane_municipality_code=farm.dane_municipality_code.value,
        total_area_hectares=farm.total_area_hectares,
        created_at=farm.created_at,
    )


def to_lot_snapshot(lot: ProductionLot) -> LotSnapshot:
    return LotSnapshot(
        id=lot.id,
        organization_id=lot.organization_id,
        farm_id=lot.farm_id,
        code=lot.code,
        lot_type=lot.lot_type,
        status=lot.status,
        current_head_count=lot.current_head_count,
        available_quantity=lot.available_quantity,
        committed_quantity=lot.committed_quantity,
        market_lock_status=lot.market_lock_status,
        current_total_weight_kg=lot.current_total_weight_kg,
        last_avg_weight_kg=lot.last_avg_weight_kg,
        version=lot.version,
        opened_at=lot.opened_at,
        closed_at=lot.closed_at,
    )


def to_livestock_event_snapshot(event: LivestockEvent) -> LivestockEventSnapshot:
    return LivestockEventSnapshot(
        id=event.id,
        organization_id=event.organization_id,
        lot_id=event.lot_id,
        client_event_id=event.client_event_id,
        event_type=event.event_type,
        head_delta=event.head_delta,
        weight_kg=event.weight_kg,
        unit_cost_cop=event.unit_cost_cop,
        related_lot_id=event.related_lot_id,
        notes=event.notes,
        occurred_at=event.occurred_at,
        created_at=event.created_at,
    )
