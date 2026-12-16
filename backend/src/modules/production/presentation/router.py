from typing import Annotated, NoReturn
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Body,
    Depends,
    HTTPException,
    Query,
    Response,
    status,
)

from src.modules.identity.contracts import ActorRole, TenantActor, require_roles
from src.modules.production.application.dtos import (
    CloseProductionLotCommand,
    CreateFarmCommand,
    CreateProductionLotCommand,
    ListProductionLotsQuery,
    RecordLivestockEventCommand,
    TransferWeanedCalvesCommand,
)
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
from src.modules.production.domain.enums import LotStatus, LotType
from src.modules.production.domain.exceptions import (
    ProductionConflictError,
    ProductionNotFoundError,
    ProductionValidationError,
)
from src.modules.production.domain.ports import ProductionUnitOfWorkPort
from src.modules.production.presentation.dependencies import (
    OutboxPumpPort,
    get_close_lot_use_case,
    get_create_farm_use_case,
    get_create_lot_use_case,
    get_list_farms_use_case,
    get_list_lots_use_case,
    get_lot_detail_use_case,
    get_outbox_pump,
    get_production_uow,
    get_record_event_use_case,
    get_transfer_calves_use_case,
)
from src.modules.production.presentation.schemas import (
    CloseProductionLotRequest,
    CreateFarmRequest,
    CreateProductionLotRequest,
    FarmResponse,
    LivestockEventResponse,
    ProductionLotDetailResponse,
    ProductionLotResponse,
    RecordLivestockEventRequest,
    RecordLivestockEventResponse,
    TransferWeanedCalvesRequest,
    TransferWeanedCalvesResponse,
)
from src.shared.kernel.errors import ConcurrencyConflictError, InvariantViolationError
from src.shared.kernel.value_objects import MoneyCOP, WeightKg

router = APIRouter(prefix="/api/v1", tags=["production"])


def _raise_http_for_production_error(exc: Exception) -> NoReturn:
    if isinstance(exc, ProductionNotFoundError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    if isinstance(exc, (ProductionConflictError, ConcurrencyConflictError)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    if isinstance(exc, (ProductionValidationError, InvariantViolationError, TypeError, ValueError)):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    raise exc


@router.post(
    "/farms",
    response_model=FarmResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_farm(
    payload: CreateFarmRequest,
    _actor: Annotated[TenantActor, Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER))],
    uow: Annotated[ProductionUnitOfWorkPort, Depends(get_production_uow)],
    use_case: Annotated[CreateFarmUseCase, Depends(get_create_farm_use_case)],
) -> FarmResponse:
    command = CreateFarmCommand(
        name=payload.name,
        sector_type=payload.sector_type,
        dane_municipality_code=payload.dane_municipality_code,
        total_area_hectares=payload.total_area_hectares,
    )
    try:
        snapshot = await use_case.execute(uow, command)
    except Exception as exc:
        _raise_http_for_production_error(exc)
    return FarmResponse.from_snapshot(snapshot)


@router.get(
    "/farms",
    response_model=list[FarmResponse],
    status_code=status.HTTP_200_OK,
)
async def list_farms(
    _actor: Annotated[
        TenantActor,
        Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER, ActorRole.OPERATOR)),
    ],
    uow: Annotated[ProductionUnitOfWorkPort, Depends(get_production_uow)],
    use_case: Annotated[ListFarmsUseCase, Depends(get_list_farms_use_case)],
) -> list[FarmResponse]:
    snapshots = await use_case.execute(uow)
    return [FarmResponse.from_snapshot(item) for item in snapshots]


@router.post(
    "/lots",
    response_model=ProductionLotResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_production_lot(
    payload: CreateProductionLotRequest,
    _actor: Annotated[TenantActor, Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER))],
    uow: Annotated[ProductionUnitOfWorkPort, Depends(get_production_uow)],
    use_case: Annotated[CreateProductionLotUseCase, Depends(get_create_lot_use_case)],
) -> ProductionLotResponse:
    try:
        avg_weight = (
            WeightKg(payload.initial_avg_weight_kg)
            if payload.initial_avg_weight_kg is not None
            else None
        )
        command = CreateProductionLotCommand(
            farm_id=payload.farm_id,
            code=payload.code,
            lot_type=payload.lot_type,
            initial_head_count=payload.initial_head_count,
            initial_avg_weight_kg=avg_weight,
        )
        snapshot = await use_case.execute(uow, command)
    except Exception as exc:
        _raise_http_for_production_error(exc)
    return ProductionLotResponse.from_snapshot(snapshot)


@router.get(
    "/lots",
    response_model=list[ProductionLotResponse],
    status_code=status.HTTP_200_OK,
)
async def list_production_lots(
    _actor: Annotated[
        TenantActor,
        Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER, ActorRole.OPERATOR)),
    ],
    uow: Annotated[ProductionUnitOfWorkPort, Depends(get_production_uow)],
    use_case: Annotated[ListProductionLotsUseCase, Depends(get_list_lots_use_case)],
    farm_id: Annotated[UUID | None, Query()] = None,
    lot_type: Annotated[LotType | None, Query()] = None,
    lot_status: Annotated[LotStatus | None, Query(alias="status")] = None,
) -> list[ProductionLotResponse]:
    query = ListProductionLotsQuery(
        farm_id=farm_id,
        lot_type=lot_type,
        status=lot_status,
    )
    snapshots = await use_case.execute(uow, query)
    return [ProductionLotResponse.from_snapshot(item) for item in snapshots]


@router.post(
    "/lots/transfers",
    response_model=TransferWeanedCalvesResponse,
    status_code=status.HTTP_201_CREATED,
)
async def transfer_weaned_calves(
    payload: TransferWeanedCalvesRequest,
    response: Response,
    background_tasks: BackgroundTasks,
    actor: Annotated[TenantActor, Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER))],
    uow: Annotated[ProductionUnitOfWorkPort, Depends(get_production_uow)],
    use_case: Annotated[TransferWeanedCalvesUseCase, Depends(get_transfer_calves_use_case)],
    outbox_pump: Annotated[OutboxPumpPort, Depends(get_outbox_pump)],
) -> TransferWeanedCalvesResponse:
    try:
        command = TransferWeanedCalvesCommand(
            client_event_id=payload.client_event_id,
            source_lot_id=payload.source_lot_id,
            destination_lot_id=payload.destination_lot_id,
            head_count=payload.head_count,
            unit_value_cop=MoneyCOP(payload.unit_value_cop),
            occurred_at=payload.occurred_at,
            avg_weight_kg=(
                WeightKg(payload.avg_weight_kg)
                if payload.avg_weight_kg is not None
                else None
            ),
            notes=payload.notes,
            expected_source_version=payload.expected_source_version,
            expected_destination_version=payload.expected_destination_version,
        )
        result = await use_case.execute(uow, command)
    except Exception as exc:
        _raise_http_for_production_error(exc)

    if result.idempotent_replay:
        response.status_code = status.HTTP_200_OK
    else:
        outbox_pump.schedule_post_commit(background_tasks, actor.organization_id)

    return TransferWeanedCalvesResponse(
        source_lot=ProductionLotResponse.from_snapshot(result.source_lot),
        destination_lot=ProductionLotResponse.from_snapshot(result.destination_lot),
        outbound_event=LivestockEventResponse.from_snapshot(result.outbound_event),
        inbound_event=LivestockEventResponse.from_snapshot(result.inbound_event),
        idempotent_replay=result.idempotent_replay,
    )


@router.get(
    "/lots/{lot_id}",
    response_model=ProductionLotDetailResponse,
    status_code=status.HTTP_200_OK,
)
async def get_production_lot_detail(
    lot_id: UUID,
    _actor: Annotated[
        TenantActor,
        Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER, ActorRole.OPERATOR)),
    ],
    uow: Annotated[ProductionUnitOfWorkPort, Depends(get_production_uow)],
    use_case: Annotated[GetProductionLotDetailUseCase, Depends(get_lot_detail_use_case)],
) -> ProductionLotDetailResponse:
    try:
        detail = await use_case.execute(uow, lot_id)
    except Exception as exc:
        _raise_http_for_production_error(exc)
    return ProductionLotDetailResponse(
        lot=ProductionLotResponse.from_snapshot(detail.lot),
        events=[LivestockEventResponse.from_snapshot(item) for item in detail.events],
    )


@router.get(
    "/lots/{lot_id}/events",
    response_model=list[LivestockEventResponse],
    status_code=status.HTTP_200_OK,
)
async def list_lot_events(
    lot_id: UUID,
    _actor: Annotated[
        TenantActor,
        Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER, ActorRole.OPERATOR)),
    ],
    uow: Annotated[ProductionUnitOfWorkPort, Depends(get_production_uow)],
    use_case: Annotated[GetProductionLotDetailUseCase, Depends(get_lot_detail_use_case)],
) -> list[LivestockEventResponse]:
    try:
        detail = await use_case.execute(uow, lot_id)
    except Exception as exc:
        _raise_http_for_production_error(exc)
    return [LivestockEventResponse.from_snapshot(item) for item in detail.events]


@router.post(
    "/lots/{lot_id}/events",
    response_model=RecordLivestockEventResponse,
    status_code=status.HTTP_201_CREATED,
)
async def record_livestock_event(
    lot_id: UUID,
    payload: RecordLivestockEventRequest,
    response: Response,
    background_tasks: BackgroundTasks,
    actor: Annotated[
        TenantActor,
        Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER, ActorRole.OPERATOR)),
    ],
    uow: Annotated[ProductionUnitOfWorkPort, Depends(get_production_uow)],
    use_case: Annotated[RecordLivestockEventUseCase, Depends(get_record_event_use_case)],
    outbox_pump: Annotated[OutboxPumpPort, Depends(get_outbox_pump)],
) -> RecordLivestockEventResponse:
    try:
        command = RecordLivestockEventCommand(
            lot_id=lot_id,
            client_event_id=payload.client_event_id,
            event_type=payload.event_type,
            head_count=payload.head_count,
            weight_kg=WeightKg(payload.weight_kg) if payload.weight_kg is not None else None,
            unit_cost_cop=(
                MoneyCOP(payload.unit_cost_cop) if payload.unit_cost_cop is not None else None
            ),
            occurred_at=payload.occurred_at,
            notes=payload.notes,
            expected_version=payload.expected_version,
        )
        result = await use_case.execute(uow, command)
    except Exception as exc:
        _raise_http_for_production_error(exc)

    if result.idempotent_replay:
        response.status_code = status.HTTP_200_OK
    else:
        outbox_pump.schedule_post_commit(background_tasks, actor.organization_id)

    return RecordLivestockEventResponse(
        lot=ProductionLotResponse.from_snapshot(result.lot),
        event=LivestockEventResponse.from_snapshot(result.event),
        idempotent_replay=result.idempotent_replay,
    )


@router.post(
    "/lots/{lot_id}/close",
    response_model=ProductionLotResponse,
    status_code=status.HTTP_200_OK,
)
async def close_production_lot(
    lot_id: UUID,
    _actor: Annotated[TenantActor, Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER))],
    uow: Annotated[ProductionUnitOfWorkPort, Depends(get_production_uow)],
    use_case: Annotated[CloseProductionLotUseCase, Depends(get_close_lot_use_case)],
    payload: Annotated[CloseProductionLotRequest | None, Body()] = None,
) -> ProductionLotResponse:
    resolved_payload = payload or CloseProductionLotRequest()
    command = CloseProductionLotCommand(
        lot_id=lot_id,
        closed_at=resolved_payload.closed_at,
        expected_version=resolved_payload.expected_version,
    )
    try:
        snapshot = await use_case.execute(uow, command)
    except Exception as exc:
        _raise_http_for_production_error(exc)
    return ProductionLotResponse.from_snapshot(snapshot)
