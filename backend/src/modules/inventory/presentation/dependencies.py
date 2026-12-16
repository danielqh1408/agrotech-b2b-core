from typing import Annotated, Protocol, runtime_checkable
from uuid import UUID

from fastapi import BackgroundTasks, Depends, Request

from src.modules.identity.contracts import get_tenant_uow
from src.modules.inventory.application.use_cases import (
    CreateInventoryItemUseCase,
    GetInventoryItemDetailUseCase,
    ListInventoryItemsUseCase,
    ListInventoryMovementsUseCase,
    RecordInventoryAdjustmentUseCase,
    RecordInventoryConsumptionUseCase,
    RecordInventoryPurchaseUseCase,
)
from src.modules.inventory.domain.ports import InventoryUnitOfWorkPort
from src.modules.inventory.infrastructure.container import InventoryContainer
from src.shared.database import TenantUnitOfWork


@runtime_checkable
class InventoryOutboxPumpPort(Protocol):
    def schedule_post_commit(
        self,
        background_tasks: BackgroundTasks,
        organization_id: UUID,
    ) -> None:
        ...


def get_inventory_container(request: Request) -> InventoryContainer:
    container = getattr(request.app.state, "inventory_container", None)
    if not isinstance(container, InventoryContainer):
        raise RuntimeError("inventory_container is not configured on app.state")
    return container


def get_outbox_pump(request: Request) -> InventoryOutboxPumpPort:
    pump = getattr(request.app.state, "outbox_pump", None)
    if not isinstance(pump, InventoryOutboxPumpPort):
        raise RuntimeError("outbox_pump is not configured on app.state")
    return pump


def get_inventory_uow(
    tenant_uow: Annotated[TenantUnitOfWork, Depends(get_tenant_uow)],
    container: Annotated[InventoryContainer, Depends(get_inventory_container)],
) -> InventoryUnitOfWorkPort:
    return container.uow_factory(tenant_uow)


def get_create_item_use_case(
    container: Annotated[InventoryContainer, Depends(get_inventory_container)],
) -> CreateInventoryItemUseCase:
    return container.create_item


def get_list_items_use_case(
    container: Annotated[InventoryContainer, Depends(get_inventory_container)],
) -> ListInventoryItemsUseCase:
    return container.list_items


def get_item_detail_use_case(
    container: Annotated[InventoryContainer, Depends(get_inventory_container)],
) -> GetInventoryItemDetailUseCase:
    return container.get_item_detail


def get_list_movements_use_case(
    container: Annotated[InventoryContainer, Depends(get_inventory_container)],
) -> ListInventoryMovementsUseCase:
    return container.list_movements


def get_record_purchase_use_case(
    container: Annotated[InventoryContainer, Depends(get_inventory_container)],
) -> RecordInventoryPurchaseUseCase:
    return container.record_purchase


def get_record_consumption_use_case(
    container: Annotated[InventoryContainer, Depends(get_inventory_container)],
) -> RecordInventoryConsumptionUseCase:
    return container.record_consumption


def get_record_adjustment_use_case(
    container: Annotated[InventoryContainer, Depends(get_inventory_container)],
) -> RecordInventoryAdjustmentUseCase:
    return container.record_adjustment
