from dataclasses import dataclass
from uuid import UUID

from src.modules.production.domain.enums import LotStatus, LotType, MarketLockStatus
from src.shared.kernel.value_objects import WeightKg


@dataclass(frozen=True, slots=True)
class LotSnapshotDTO:
    organization_id: UUID
    lot_id: UUID
    farm_id: UUID
    code: str
    lot_type: LotType
    status: LotStatus
    current_head_count: int
    available_quantity: int
    committed_quantity: int
    market_lock_status: MarketLockStatus
    current_total_weight: WeightKg
    version: int
