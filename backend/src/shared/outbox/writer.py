from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.kernel.events import DomainEvent
from src.shared.outbox.models import OutboxEventModel


class OutboxWriter:
    @staticmethod
    async def stage(session: AsyncSession, event: DomainEvent) -> OutboxEventModel:
        record = OutboxEventModel(
            id=event.event_id,
            organization_id=event.organization_id,
            event_type=event.event_type,
            aggregate_type=event.aggregate_type,
            aggregate_id=event.aggregate_id,
            payload=event.payload,
            occurred_at=event.occurred_at,
        )
        session.add(record)
        return record
