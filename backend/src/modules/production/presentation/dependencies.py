from typing import Annotated, Protocol, runtime_checkable
from uuid import UUID

from fastapi import BackgroundTasks, Depends, Request

from src.modules.identity.contracts import get_tenant_uow
from src.modules.production.application.use_cases import (
    CloseProductionLotUseCase,
    CreateFarmUseCase,
    CreateProductionLotUseCase,
    GetProductionLotDetailUseCase,
    ListFarmsUseCase,
    ListProductionLotsUseCase,
    RecordLivestockEventUseCase,
    TransferWeanedCalvesUseCase,
)
from src.modules.production.domain.ports import ProductionUnitOfWorkPort
from src.modules.production.infrastructure.container import ProductionContainer
from src.shared.database import TenantUnitOfWork


@runtime_checkable
class OutboxPumpPort(Protocol):
    def schedule_post_commit(
        self,
        background_tasks: BackgroundTasks,
        organization_id: UUID,
    ) -> None:
        ...


def get_production_container(request: Request) -> ProductionContainer:
    container = getattr(request.app.state, "production_container", None)
    if not isinstance(container, ProductionContainer):
        raise RuntimeError("production_container is not configured on app.state")
    return container


def get_outbox_pump(request: Request) -> OutboxPumpPort:
    pump = getattr(request.app.state, "outbox_pump", None)
    if not isinstance(pump, OutboxPumpPort):
        raise RuntimeError("outbox_pump is not configured on app.state")
    return pump


def get_production_uow(
    tenant_uow: Annotated[TenantUnitOfWork, Depends(get_tenant_uow)],
    container: Annotated[ProductionContainer, Depends(get_production_container)],
) -> ProductionUnitOfWorkPort:
    return container.uow_factory(tenant_uow)


def get_create_farm_use_case(
    container: Annotated[ProductionContainer, Depends(get_production_container)],
) -> CreateFarmUseCase:
    return container.create_farm


def get_list_farms_use_case(
    container: Annotated[ProductionContainer, Depends(get_production_container)],
) -> ListFarmsUseCase:
    return container.list_farms


def get_create_lot_use_case(
    container: Annotated[ProductionContainer, Depends(get_production_container)],
) -> CreateProductionLotUseCase:
    return container.create_lot


def get_list_lots_use_case(
    container: Annotated[ProductionContainer, Depends(get_production_container)],
) -> ListProductionLotsUseCase:
    return container.list_lots


def get_lot_detail_use_case(
    container: Annotated[ProductionContainer, Depends(get_production_container)],
) -> GetProductionLotDetailUseCase:
    return container.get_lot_detail


def get_record_event_use_case(
    container: Annotated[ProductionContainer, Depends(get_production_container)],
) -> RecordLivestockEventUseCase:
    return container.record_event


def get_transfer_calves_use_case(
    container: Annotated[ProductionContainer, Depends(get_production_container)],
) -> TransferWeanedCalvesUseCase:
    return container.transfer_calves


def get_close_lot_use_case(
    container: Annotated[ProductionContainer, Depends(get_production_container)],
) -> CloseProductionLotUseCase:
    return container.close_lot
