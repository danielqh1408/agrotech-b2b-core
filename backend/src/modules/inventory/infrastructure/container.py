from collections.abc import Callable
from dataclasses import dataclass

from src.modules.inventory.application.use_cases import (
    CreateInventoryItemUseCase,
    GetInventoryItemDetailUseCase,
    ListInventoryItemsUseCase,
    ListInventoryMovementsUseCase,
    RecordInventoryAdjustmentUseCase,
    RecordInventoryConsumptionUseCase,
    RecordInventoryPurchaseUseCase,
)
from src.modules.inventory.contracts.ports import InventoryQueryPort
from src.modules.inventory.domain.ports import InventoryUnitOfWorkPort
from src.modules.inventory.infrastructure.query_adapter import SqlAlchemyInventoryQueryAdapter
from src.modules.inventory.infrastructure.repository import SqlAlchemyInventoryUnitOfWork
from src.modules.production.contracts import ProductionQueryPort
from src.shared.database import TenantUnitOfWork

InventoryUoWFactory = Callable[[TenantUnitOfWork], InventoryUnitOfWorkPort]


def default_inventory_uow_factory(tenant_uow: TenantUnitOfWork) -> InventoryUnitOfWorkPort:
    return SqlAlchemyInventoryUnitOfWork(tenant_uow)


@dataclass(frozen=True, slots=True)
class InventoryContainer:
    uow_factory: InventoryUoWFactory
    query_port: InventoryQueryPort
    create_item: CreateInventoryItemUseCase
    list_items: ListInventoryItemsUseCase
    get_item_detail: GetInventoryItemDetailUseCase
    list_movements: ListInventoryMovementsUseCase
    record_purchase: RecordInventoryPurchaseUseCase
    record_consumption: RecordInventoryConsumptionUseCase
    record_adjustment: RecordInventoryAdjustmentUseCase


def build_inventory_container(
    *,
    production_query_port: ProductionQueryPort,
    uow_factory: InventoryUoWFactory | None = None,
    query_port: InventoryQueryPort | None = None,
) -> InventoryContainer:
    resolved_uow_factory = uow_factory or default_inventory_uow_factory
    resolved_query_port = query_port or SqlAlchemyInventoryQueryAdapter()
    return InventoryContainer(
        uow_factory=resolved_uow_factory,
        query_port=resolved_query_port,
        create_item=CreateInventoryItemUseCase(),
        list_items=ListInventoryItemsUseCase(),
        get_item_detail=GetInventoryItemDetailUseCase(),
        list_movements=ListInventoryMovementsUseCase(),
        record_purchase=RecordInventoryPurchaseUseCase(),
        record_consumption=RecordInventoryConsumptionUseCase(
            production_query=production_query_port
        ),
        record_adjustment=RecordInventoryAdjustmentUseCase(),
    )
