from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StrictInt

from src.modules.production.contracts.dtos import (
    FarmSnapshot,
    LivestockEventSnapshot,
    LotSnapshot,
)
from src.modules.production.domain.enums import (
    LivestockEventType,
    LotStatus,
    LotType,
    MarketLockStatus,
    SectorType,
)


def _reject_float_and_bool_decimal(value: Any) -> Decimal:
    if isinstance(value, (bool, float)):
        raise ValueError("Binary float and boolean inputs are forbidden; provide a string or int")
    if not isinstance(value, (Decimal, int, str)):
        raise ValueError("Expected a decimal string, integer, or Decimal")
    if isinstance(value, str) and not value.strip():
        raise ValueError("Decimal string must not be empty")
    try:
        parsed = value if isinstance(value, Decimal) else Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("Invalid decimal format") from exc
    if not parsed.is_finite():
        raise ValueError("Decimal value must be finite")
    return parsed


StrictDecimal = Annotated[Decimal, BeforeValidator(_reject_float_and_bool_decimal)]


class CreateFarmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    sector_type: SectorType
    dane_municipality_code: str = Field(min_length=5, max_length=16)
    total_area_hectares: StrictDecimal


class FarmResponse(BaseModel):
    id: UUID
    organization_id: UUID
    name: str
    sector_type: SectorType
    dane_municipality_code: str
    total_area_hectares: Decimal
    created_at: datetime

    @classmethod
    def from_snapshot(cls, snapshot: FarmSnapshot) -> "FarmResponse":
        return cls(
            id=snapshot.id,
            organization_id=snapshot.organization_id,
            name=snapshot.name,
            sector_type=snapshot.sector_type,
            dane_municipality_code=snapshot.dane_municipality_code,
            total_area_hectares=snapshot.total_area_hectares,
            created_at=snapshot.created_at,
        )


class CreateProductionLotRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    farm_id: UUID
    code: str = Field(min_length=1, max_length=64)
    lot_type: LotType
    initial_head_count: StrictInt = Field(default=0, ge=0)
    initial_avg_weight_kg: StrictDecimal | None = None


class CloseProductionLotRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    closed_at: datetime | None = None
    expected_version: StrictInt | None = Field(default=None, ge=1)


class ProductionLotResponse(BaseModel):
    id: UUID
    organization_id: UUID
    farm_id: UUID
    code: str
    lot_type: LotType
    status: LotStatus
    current_head_count: int
    available_quantity: int
    committed_quantity: int
    market_lock_status: MarketLockStatus
    current_total_weight_kg: Decimal
    last_avg_weight_kg: Decimal
    version: int
    opened_at: datetime
    closed_at: datetime | None

    @classmethod
    def from_snapshot(cls, snapshot: LotSnapshot) -> "ProductionLotResponse":
        return cls(
            id=snapshot.id,
            organization_id=snapshot.organization_id,
            farm_id=snapshot.farm_id,
            code=snapshot.code,
            lot_type=snapshot.lot_type,
            status=snapshot.status,
            current_head_count=snapshot.current_head_count,
            available_quantity=snapshot.available_quantity,
            committed_quantity=snapshot.committed_quantity,
            market_lock_status=snapshot.market_lock_status,
            current_total_weight_kg=snapshot.current_total_weight_kg.value,
            last_avg_weight_kg=snapshot.last_avg_weight_kg.value,
            version=snapshot.version,
            opened_at=snapshot.opened_at,
            closed_at=snapshot.closed_at,
        )


class RecordLivestockEventRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_event_id: UUID
    event_type: LivestockEventType
    head_count: StrictInt = Field(default=0, ge=0)
    weight_kg: StrictDecimal | None = None
    unit_cost_cop: StrictDecimal | None = None
    occurred_at: datetime
    notes: str | None = Field(default=None, max_length=2000)
    expected_version: StrictInt | None = Field(default=None, ge=1)


class LivestockEventResponse(BaseModel):
    id: UUID
    organization_id: UUID
    lot_id: UUID
    client_event_id: UUID
    event_type: LivestockEventType
    head_delta: int
    weight_kg: Decimal | None
    unit_cost_cop: Decimal | None
    related_lot_id: UUID | None
    notes: str | None
    occurred_at: datetime
    created_at: datetime

    @classmethod
    def from_snapshot(cls, snapshot: LivestockEventSnapshot) -> "LivestockEventResponse":
        return cls(
            id=snapshot.id,
            organization_id=snapshot.organization_id,
            lot_id=snapshot.lot_id,
            client_event_id=snapshot.client_event_id,
            event_type=snapshot.event_type,
            head_delta=snapshot.head_delta,
            weight_kg=snapshot.weight_kg.value if snapshot.weight_kg is not None else None,
            unit_cost_cop=(
                snapshot.unit_cost_cop.amount if snapshot.unit_cost_cop is not None else None
            ),
            related_lot_id=snapshot.related_lot_id,
            notes=snapshot.notes,
            occurred_at=snapshot.occurred_at,
            created_at=snapshot.created_at,
        )


class RecordLivestockEventResponse(BaseModel):
    lot: ProductionLotResponse
    event: LivestockEventResponse
    idempotent_replay: bool


class ProductionLotDetailResponse(BaseModel):
    lot: ProductionLotResponse
    events: list[LivestockEventResponse]


class TransferWeanedCalvesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_event_id: UUID
    source_lot_id: UUID
    destination_lot_id: UUID
    head_count: StrictInt = Field(gt=0)
    unit_value_cop: StrictDecimal
    occurred_at: datetime
    avg_weight_kg: StrictDecimal | None = None
    notes: str | None = Field(default=None, max_length=2000)
    expected_source_version: StrictInt | None = Field(default=None, ge=1)
    expected_destination_version: StrictInt | None = Field(default=None, ge=1)


class TransferWeanedCalvesResponse(BaseModel):
    source_lot: ProductionLotResponse
    destination_lot: ProductionLotResponse
    outbound_event: LivestockEventResponse
    inbound_event: LivestockEventResponse
    idempotent_replay: bool
