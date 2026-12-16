from collections.abc import Callable
from dataclasses import dataclass

from src.modules.production.application.use_cases import (
    CloseProductionLotUseCase,
    CreateFarmUseCase,
    CreateProductionLotUseCase,
    GetProductionLotDetailUseCase,
    ListFarmsUseCase,
    ListProductionLotsUseCase,
    RecordLivestockEventUseCase,
    ReleaseLotOfferUseCase,
    ReserveLotOfferUseCase,
    TransferWeanedCalvesUseCase,
)
from src.modules.production.contracts.ports import ProductionQueryPort
from src.modules.production.domain.ports import ProductionUnitOfWorkPort
from src.modules.production.domain.strategies import (
    VerticalRegistry,
    build_default_vertical_registry,
)
from src.modules.production.infrastructure.query_adapter import SqlAlchemyProductionQueryAdapter
from src.modules.production.infrastructure.repository import SqlAlchemyProductionUnitOfWork
from src.shared.database import TenantUnitOfWork

ProductionUoWFactory = Callable[[TenantUnitOfWork], ProductionUnitOfWorkPort]


def default_production_uow_factory(tenant_uow: TenantUnitOfWork) -> ProductionUnitOfWorkPort:
    return SqlAlchemyProductionUnitOfWork(tenant_uow)


@dataclass(frozen=True, slots=True)
class ProductionContainer:
    vertical_registry: VerticalRegistry
    uow_factory: ProductionUoWFactory
    query_port: ProductionQueryPort
    create_farm: CreateFarmUseCase
    list_farms: ListFarmsUseCase
    create_lot: CreateProductionLotUseCase
    list_lots: ListProductionLotsUseCase
    get_lot_detail: GetProductionLotDetailUseCase
    record_event: RecordLivestockEventUseCase
    transfer_calves: TransferWeanedCalvesUseCase
    close_lot: CloseProductionLotUseCase
    reserve_offer: ReserveLotOfferUseCase
    release_offer: ReleaseLotOfferUseCase


def build_production_container(
    *,
    vertical_registry: VerticalRegistry | None = None,
    uow_factory: ProductionUoWFactory | None = None,
    query_port: ProductionQueryPort | None = None,
) -> ProductionContainer:
    resolved_registry = vertical_registry or build_default_vertical_registry()
    resolved_uow_factory = uow_factory or default_production_uow_factory
    resolved_query_port = query_port or SqlAlchemyProductionQueryAdapter()
    return ProductionContainer(
        vertical_registry=resolved_registry,
        uow_factory=resolved_uow_factory,
        query_port=resolved_query_port,
        create_farm=CreateFarmUseCase(vertical_registry=resolved_registry),
        list_farms=ListFarmsUseCase(),
        create_lot=CreateProductionLotUseCase(vertical_registry=resolved_registry),
        list_lots=ListProductionLotsUseCase(),
        get_lot_detail=GetProductionLotDetailUseCase(),
        record_event=RecordLivestockEventUseCase(vertical_registry=resolved_registry),
        transfer_calves=TransferWeanedCalvesUseCase(),
        close_lot=CloseProductionLotUseCase(),
        reserve_offer=ReserveLotOfferUseCase(),
        release_offer=ReleaseLotOfferUseCase(),
    )
