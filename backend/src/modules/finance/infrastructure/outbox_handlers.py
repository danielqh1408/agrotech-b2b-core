from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.finance.application.use_cases import HandleInventoryConsumedEventUseCase
from src.modules.finance.infrastructure.repository import SqlAlchemySessionFinanceUnitOfWork
from src.modules.inventory.contracts import InventoryConsumedV1
from src.shared.kernel.errors import InvariantViolationError
from src.shared.kernel.events import DomainEvent
from src.shared.outbox.registry import OutboxHandler

FINANCE_INVENTORY_CONSUMPTION_CONSUMER = "finance.inventory_consumption_handler"


def build_inventory_consumed_outbox_handler(
    use_case: HandleInventoryConsumedEventUseCase,
) -> OutboxHandler:
    async def _handle(session: AsyncSession, domain_event: DomainEvent) -> None:
        consumed = InventoryConsumedV1.from_domain_event(domain_event)
        if consumed.organization_id != domain_event.organization_id:
            raise InvariantViolationError(
                "DomainEvent organization_id does not match InventoryConsumedV1 payload"
            )
        uow = SqlAlchemySessionFinanceUnitOfWork(session, domain_event.organization_id)
        await use_case.execute(uow, consumed)

    return _handle
