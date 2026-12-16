from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from src.modules.production.domain.enums import (
    LivestockEventType,
    LotStatus,
    LotType,
    MarketLockStatus,
    SectorType,
)
from src.shared.kernel.value_objects import MoneyCOP, WeightKg


@dataclass(frozen=True, slots=True)
class FarmSnapshot:
    id: UUID
    organization_id: UUID
    name: str
    sector_type: SectorType
    dane_municipality_code: str
    total_area_hectares: Decimal
    created_at: datetime


@dataclass(frozen=True, slots=True)
class LotSnapshot:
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
    current_total_weight_kg: WeightKg
    last_avg_weight_kg: WeightKg
    version: int
    opened_at: datetime
    closed_at: datetime | None


LotSnapshotDTO = LotSnapshot


@dataclass(frozen=True, slots=True)
class LivestockEventSnapshot:
    id: UUID
    organization_id: UUID
    lot_id: UUID
    client_event_id: UUID
    event_type: LivestockEventType
    head_delta: int
    weight_kg: WeightKg | None
    unit_cost_cop: MoneyCOP | None
    related_lot_id: UUID | None
    notes: str | None
    occurred_at: datetime
    created_at: datetime
