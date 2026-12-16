from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from src.shared.kernel.events import DomainEvent
from src.shared.kernel.value_objects import MoneyCOP, Quantity

INVENTORY_CONSUMED_V1 = "inventory.consumed.v1"


@dataclass(frozen=True, slots=True)
class InventoryConsumedV1:
    event_id: UUID
    movement_id: UUID
    organization_id: UUID
    farm_id: UUID
    item_id: UUID
    item_name: str
    unit_of_measure: str
    target_lot_id: UUID
    movement_date: date
    occurred_at: datetime
    quantity: Quantity
    unit_cost_cop: MoneyCOP
    total_cost_cop: MoneyCOP
    client_event_id: UUID
    notes: str | None

    def to_domain_event(self) -> DomainEvent:
        return DomainEvent(
            event_id=self.event_id,
            organization_id=self.organization_id,
            event_type=INVENTORY_CONSUMED_V1,
            aggregate_type="inventory_item",
            aggregate_id=self.item_id,
            occurred_at=self.occurred_at,
            payload={
                "movement_id": str(self.movement_id),
                "organization_id": str(self.organization_id),
                "farm_id": str(self.farm_id),
                "item_id": str(self.item_id),
                "item_name": self.item_name,
                "unit_of_measure": self.unit_of_measure,
                "target_lot_id": str(self.target_lot_id),
                "movement_date": self.movement_date.isoformat(),
                "occurred_at": self.occurred_at.isoformat(),
                "quantity": str(self.quantity.value),
                "unit_cost_cop": str(self.unit_cost_cop.amount),
                "total_cost_cop": str(self.total_cost_cop.to_total_cop()),
                "client_event_id": str(self.client_event_id),
                "notes": self.notes,
            },
        )

    @classmethod
    def from_domain_event(cls, event: DomainEvent) -> "InventoryConsumedV1":
        if event.event_type != INVENTORY_CONSUMED_V1:
            raise ValueError(f"Unexpected event_type '{event.event_type}'")
        payload = event.payload
        raw_notes = payload.get("notes")
        return cls(
            event_id=event.event_id,
            movement_id=UUID(str(payload["movement_id"])),
            organization_id=event.organization_id,
            farm_id=UUID(str(payload["farm_id"])),
            item_id=UUID(str(payload["item_id"])),
            item_name=str(payload["item_name"]),
            unit_of_measure=str(payload["unit_of_measure"]),
            target_lot_id=UUID(str(payload["target_lot_id"])),
            movement_date=date.fromisoformat(str(payload["movement_date"])),
            occurred_at=datetime.fromisoformat(str(payload["occurred_at"])),
            quantity=Quantity(Decimal(str(payload["quantity"]))),
            unit_cost_cop=MoneyCOP(Decimal(str(payload["unit_cost_cop"]))),
            total_cost_cop=MoneyCOP.from_total(Decimal(str(payload["total_cost_cop"]))),
            client_event_id=UUID(str(payload["client_event_id"])),
            notes=str(raw_notes) if raw_notes is not None else None,
        )


@dataclass(frozen=True, slots=True)
class InventoryConsumptionPostedPayload:
    organization_id: UUID
    source_event_id: UUID
    item_id: UUID
    target_lot_id: UUID
    consumed_quantity: Quantity
    unit_cost: MoneyCOP
    total_cost: MoneyCOP
    occurred_at: datetime
