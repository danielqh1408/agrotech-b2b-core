from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from src.modules.production.domain.enums import LivestockEventType
from src.shared.kernel.events import DomainEvent
from src.shared.kernel.value_objects import MoneyCOP, WeightKg

LIVESTOCK_EVENT_RECORDED_V1 = "production.livestock_event_recorded.v1"
LOT_TRANSFERRED_V1 = "production.lot_transferred.v1"


@dataclass(frozen=True, slots=True)
class LivestockEventRecordedV1:
    event_id: UUID
    organization_id: UUID
    lot_id: UUID
    client_event_id: UUID
    livestock_event_id: UUID
    event_type: LivestockEventType
    head_delta: int
    weight_kg: WeightKg | None
    unit_cost_cop: MoneyCOP | None
    current_head_count: int
    available_quantity: int
    current_total_weight_kg: WeightKg
    occurred_at: datetime

    def to_domain_event(self) -> DomainEvent:
        return DomainEvent(
            event_id=self.event_id,
            organization_id=self.organization_id,
            event_type=LIVESTOCK_EVENT_RECORDED_V1,
            aggregate_type="production_lot",
            aggregate_id=self.lot_id,
            occurred_at=self.occurred_at,
            payload={
                "organization_id": str(self.organization_id),
                "lot_id": str(self.lot_id),
                "client_event_id": str(self.client_event_id),
                "livestock_event_id": str(self.livestock_event_id),
                "event_type": self.event_type.value,
                "head_delta": self.head_delta,
                "weight_kg": str(self.weight_kg.value) if self.weight_kg is not None else None,
                "unit_cost_cop": (
                    str(self.unit_cost_cop.amount) if self.unit_cost_cop is not None else None
                ),
                "current_head_count": self.current_head_count,
                "available_quantity": self.available_quantity,
                "current_total_weight_kg": str(self.current_total_weight_kg.value),
                "occurred_at": self.occurred_at.isoformat(),
            },
        )

    @classmethod
    def from_domain_event(cls, event: DomainEvent) -> "LivestockEventRecordedV1":
        if event.event_type != LIVESTOCK_EVENT_RECORDED_V1:
            raise ValueError(f"Unexpected event_type '{event.event_type}'")
        payload = event.payload
        raw_weight = payload.get("weight_kg")
        raw_cost = payload.get("unit_cost_cop")
        return cls(
            event_id=event.event_id,
            organization_id=event.organization_id,
            lot_id=UUID(str(payload["lot_id"])),
            client_event_id=UUID(str(payload["client_event_id"])),
            livestock_event_id=UUID(str(payload["livestock_event_id"])),
            event_type=LivestockEventType(str(payload["event_type"])),
            head_delta=int(payload["head_delta"]),
            weight_kg=WeightKg(Decimal(str(raw_weight))) if raw_weight is not None else None,
            unit_cost_cop=MoneyCOP(Decimal(str(raw_cost))) if raw_cost is not None else None,
            current_head_count=int(payload["current_head_count"]),
            available_quantity=int(payload["available_quantity"]),
            current_total_weight_kg=WeightKg(Decimal(str(payload["current_total_weight_kg"]))),
            occurred_at=datetime.fromisoformat(str(payload["occurred_at"])),
        )


@dataclass(frozen=True, slots=True)
class LotTransferredV1:
    event_id: UUID
    organization_id: UUID
    client_event_id: UUID
    source_lot_id: UUID
    destination_lot_id: UUID
    outbound_event_id: UUID
    inbound_event_id: UUID
    head_count: int
    avg_weight_kg: WeightKg | None
    total_transferred_weight_kg: WeightKg
    unit_value_cop: MoneyCOP
    total_transfer_value_cop: MoneyCOP
    occurred_at: datetime

    def to_domain_event(self) -> DomainEvent:
        return DomainEvent(
            event_id=self.event_id,
            organization_id=self.organization_id,
            event_type=LOT_TRANSFERRED_V1,
            aggregate_type="production_lot_transfer",
            aggregate_id=self.source_lot_id,
            occurred_at=self.occurred_at,
            payload={
                "organization_id": str(self.organization_id),
                "client_event_id": str(self.client_event_id),
                "source_lot_id": str(self.source_lot_id),
                "destination_lot_id": str(self.destination_lot_id),
                "outbound_event_id": str(self.outbound_event_id),
                "inbound_event_id": str(self.inbound_event_id),
                "head_count": self.head_count,
                "avg_weight_kg": (
                    str(self.avg_weight_kg.value) if self.avg_weight_kg is not None else None
                ),
                "total_transferred_weight_kg": str(self.total_transferred_weight_kg.value),
                "unit_value_cop": str(self.unit_value_cop.amount),
                "total_transfer_value_cop": str(self.total_transfer_value_cop.amount),
                "occurred_at": self.occurred_at.isoformat(),
            },
        )

    @classmethod
    def from_domain_event(cls, event: DomainEvent) -> "LotTransferredV1":
        if event.event_type != LOT_TRANSFERRED_V1:
            raise ValueError(f"Unexpected event_type '{event.event_type}'")
        payload = event.payload
        raw_avg_weight = payload.get("avg_weight_kg")
        return cls(
            event_id=event.event_id,
            organization_id=event.organization_id,
            client_event_id=UUID(str(payload["client_event_id"])),
            source_lot_id=UUID(str(payload["source_lot_id"])),
            destination_lot_id=UUID(str(payload["destination_lot_id"])),
            outbound_event_id=UUID(str(payload["outbound_event_id"])),
            inbound_event_id=UUID(str(payload["inbound_event_id"])),
            head_count=int(payload["head_count"]),
            avg_weight_kg=(
                WeightKg(Decimal(str(raw_avg_weight))) if raw_avg_weight is not None else None
            ),
            total_transferred_weight_kg=WeightKg(
                Decimal(str(payload["total_transferred_weight_kg"]))
            ),
            unit_value_cop=MoneyCOP(Decimal(str(payload["unit_value_cop"]))),
            total_transfer_value_cop=MoneyCOP(Decimal(str(payload["total_transfer_value_cop"]))),
            occurred_at=datetime.fromisoformat(str(payload["occurred_at"])),
        )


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
