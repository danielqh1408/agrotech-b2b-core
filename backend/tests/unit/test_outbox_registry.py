from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.kernel.events import DomainEvent
from src.shared.outbox.registry import EventRegistry


async def _sample_consumer(_session: AsyncSession, _event: DomainEvent) -> None:
    return None


def test_event_registry_register_and_lookup() -> None:
    registry = EventRegistry()
    registry.register("inventory.consumption_posted", "finance.record_expense", _sample_consumer)

    consumers = registry.get_consumers("inventory.consumption_posted")
    assert len(consumers) == 1
    assert consumers[0].consumer_name == "finance.record_expense"
    assert registry.registered_event_types() == ("inventory.consumption_posted",)
    assert registry.get_consumers("unknown.event") == ()


def test_event_registry_rejects_duplicates_and_blanks() -> None:
    registry = EventRegistry()
    registry.register("production.weaning", "finance.transfer_cost", _sample_consumer)

    with pytest.raises(ValueError):
        registry.register("production.weaning", "finance.transfer_cost", _sample_consumer)

    with pytest.raises(ValueError):
        registry.register(" ", "valid.consumer", _sample_consumer)

    with pytest.raises(ValueError):
        registry.register("valid.event", "", _sample_consumer)

    assert uuid4() != uuid4()
