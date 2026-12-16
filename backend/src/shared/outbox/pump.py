from uuid import UUID, uuid4

from fastapi import BackgroundTasks
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.shared.database import TenantUnitOfWork, get_session_factory
from src.shared.kernel.events import DomainEvent
from src.shared.outbox.models import DeliveryStatus, OutboxDeliveryModel, OutboxEventModel
from src.shared.outbox.registry import EventRegistry


class InProcessOutboxPump:
    def __init__(
        self,
        registry: EventRegistry,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self._registry = registry
        self._session_factory = session_factory

    def schedule_post_commit(
        self,
        background_tasks: BackgroundTasks,
        organization_id: UUID,
    ) -> None:
        background_tasks.add_task(self.drain_for_organization, organization_id)

    async def drain_for_organization(self, organization_id: UUID) -> int:
        processed_count = 0
        async with TenantUnitOfWork(
            organization_id,
            session_factory=self._session_factory,
        ) as session:
            events_result = await session.execute(
                select(OutboxEventModel).order_by(
                    OutboxEventModel.occurred_at.asc(),
                    OutboxEventModel.created_at.asc(),
                )
            )
            events = events_result.scalars().all()
            deliveries_result = await session.execute(
                select(
                    OutboxDeliveryModel.event_id,
                    OutboxDeliveryModel.consumer_name,
                ).where(OutboxDeliveryModel.status == DeliveryStatus.PROCESSED)
            )
            processed_pairs = {
                (row.event_id, row.consumer_name) for row in deliveries_result.all()
            }
            for event_row in events:
                consumers = self._registry.get_consumers(event_row.event_type)
                if not consumers:
                    continue
                domain_event = DomainEvent(
                    event_id=event_row.id,
                    organization_id=event_row.organization_id,
                    event_type=event_row.event_type,
                    aggregate_type=event_row.aggregate_type,
                    aggregate_id=event_row.aggregate_id,
                    occurred_at=event_row.occurred_at,
                    payload=dict(event_row.payload),
                )
                for consumer in consumers:
                    key = (event_row.id, consumer.consumer_name)
                    if key in processed_pairs:
                        continue
                    try:
                        async with session.begin_nested():
                            await consumer.handler(session, domain_event)
                    except Exception as exc:
                        session.add(
                            OutboxDeliveryModel(
                                id=uuid4(),
                                organization_id=organization_id,
                                event_id=event_row.id,
                                consumer_name=consumer.consumer_name,
                                status=DeliveryStatus.FAILED,
                                error_message=str(exc),
                            )
                        )
                    else:
                        session.add(
                            OutboxDeliveryModel(
                                id=uuid4(),
                                organization_id=organization_id,
                                event_id=event_row.id,
                                consumer_name=consumer.consumer_name,
                                status=DeliveryStatus.PROCESSED,
                                error_message=None,
                            )
                        )
                        processed_pairs.add(key)
                        processed_count += 1
        return processed_count

    async def drain_on_startup(self) -> int:
        factory = self._session_factory or get_session_factory()
        try:
            async with factory() as session:
                result = await session.execute(text("SELECT id FROM identity.organizations"))
                organization_ids = [
                    org_id if isinstance(org_id, UUID) else UUID(str(org_id))
                    for org_id in result.scalars().all()
                ]
        except (SQLAlchemyError, OSError):
            return 0

        total_processed = 0
        for organization_id in organization_ids:
            try:
                total_processed += await self.drain_for_organization(organization_id)
            except (SQLAlchemyError, OSError):
                continue
        return total_processed
