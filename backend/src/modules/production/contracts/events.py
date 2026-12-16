from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from src.shared.kernel.value_objects import MoneyCOP, WeightKg


@dataclass(frozen=True, slots=True)
class WeaningCostTransferPayload:
    organization_id: UUID
    source_event_id: UUID
    source_breeding_lot_id: UUID
    target_fattening_lot_id: UUID
    transferred_head_count: int
    transferred_weight: WeightKg
    allocated_cost: MoneyCOP
    occurred_at: datetime


@dataclass(frozen=True, slots=True)
class LotMortalityRecordedPayload:
    organization_id: UUID
    source_event_id: UUID
    lot_id: UUID
    dead_head_count: int
    economic_loss: MoneyCOP
    occurred_at: datetime
