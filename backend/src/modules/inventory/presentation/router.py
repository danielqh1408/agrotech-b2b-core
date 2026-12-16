from typing import Annotated, NoReturn
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Response,
    status,
)

from src.modules.identity.contracts import ActorRole, TenantActor, require_roles
from src.modules.inventory.application.dtos import (
    CreateInventoryItemCommand,
    ListInventoryItemsQuery,
    RecordInventoryAdjustmentCommand,
    RecordInventoryConsumptionCommand,
    RecordInventoryPurchaseCommand,
)
from src.modules.inventory.application.use_cases import (
    CreateInventoryItemUseCase,
    GetInventoryItemDetailUseCase,
    ListInventoryItemsUseCase,
    ListInventoryMovementsUseCase,
    RecordInventoryAdjustmentUseCase,
    RecordInventoryConsumptionUseCase,
    RecordInventoryPurchaseUseCase,
)
from src.modules.inventory.domain.exceptions import (
    InvalidInventoryOperationError,
    InventoryConflictError,
    InventoryNotFoundError,
)
from src.modules.inventory.domain.ports import InventoryUnitOfWorkPort
from src.modules.inventory.presentation.dependencies import (
    InventoryOutboxPumpPort,
    get_create_item_use_case,
    get_inventory_uow,
    get_item_detail_use_case,
    get_list_items_use_case,
    get_list_movements_use_case,
    get_outbox_pump,
    get_record_adjustment_use_case,
    get_record_consumption_use_case,
    get_record_purchase_use_case,
)
from src.modules.inventory.presentation.schemas import (
    CreateInventoryItemRequest,
    InventoryItemDetailResponse,
    InventoryItemResponse,
    InventoryMovementResponse,
    RecordInventoryAdjustmentRequest,
    RecordInventoryConsumptionRequest,
    RecordInventoryMovementResponse,
    RecordInventoryPurchaseRequest,
)
from src.shared.kernel.errors import ConcurrencyConflictError, InvariantViolationError
from src.shared.kernel.value_objects import MoneyCOP, Quantity

router = APIRouter(prefix="/api/v1/inventory", tags=["inventory"])


def _raise_http_for_inventory_error(exc: Exception) -> NoReturn:
    if isinstance(exc, InventoryNotFoundError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    if isinstance(exc, (InventoryConflictError, ConcurrencyConflictError)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    if isinstance(
        exc,
        (InvalidInventoryOperationError, InvariantViolationError, TypeError, ValueError),
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    raise exc


@router.post(
    "/items",
    response_model=InventoryItemResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_inventory_item(
    payload: CreateInventoryItemRequest,
    _actor: Annotated[TenantActor, Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER))],
    uow: Annotated[InventoryUnitOfWorkPort, Depends(get_inventory_uow)],
    use_case: Annotated[CreateInventoryItemUseCase, Depends(get_create_item_use_case)],
) -> InventoryItemResponse:
    try:
        command = CreateInventoryItemCommand(
            sku=payload.sku,
            name=payload.name,
            unit_of_measure=payload.unit_of_measure,
            min_stock_alert=Quantity(payload.min_stock_alert),
        )
        snapshot = await use_case.execute(uow, command)
    except Exception as exc:
        _raise_http_for_inventory_error(exc)
    return InventoryItemResponse.from_snapshot(snapshot)


@router.get(
    "/items",
    response_model=list[InventoryItemResponse],
    status_code=status.HTTP_200_OK,
)
async def list_inventory_items(
    _actor: Annotated[
        TenantActor,
        Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER, ActorRole.OPERATOR)),
    ],
    uow: Annotated[InventoryUnitOfWorkPort, Depends(get_inventory_uow)],
    use_case: Annotated[ListInventoryItemsUseCase, Depends(get_list_items_use_case)],
    low_stock_only: Annotated[bool, Query()] = False,
) -> list[InventoryItemResponse]:
    snapshots = await use_case.execute(
        uow,
        ListInventoryItemsQuery(low_stock_only=low_stock_only),
    )
    return [InventoryItemResponse.from_snapshot(item) for item in snapshots]


@router.get(
    "/items/{item_id}",
    response_model=InventoryItemDetailResponse,
    status_code=status.HTTP_200_OK,
)
async def get_inventory_item_detail(
    item_id: UUID,
    _actor: Annotated[
        TenantActor,
        Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER, ActorRole.OPERATOR)),
    ],
    uow: Annotated[InventoryUnitOfWorkPort, Depends(get_inventory_uow)],
    use_case: Annotated[GetInventoryItemDetailUseCase, Depends(get_item_detail_use_case)],
) -> InventoryItemDetailResponse:
    try:
        detail = await use_case.execute(uow, item_id)
    except Exception as exc:
        _raise_http_for_inventory_error(exc)
    return InventoryItemDetailResponse(
        item=InventoryItemResponse.from_snapshot(detail.item),
        movements=[InventoryMovementResponse.from_snapshot(m) for m in detail.movements],
    )


@router.get(
    "/items/{item_id}/movements",
    response_model=list[InventoryMovementResponse],
    status_code=status.HTTP_200_OK,
)
async def list_inventory_movements(
    item_id: UUID,
    _actor: Annotated[
        TenantActor,
        Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER, ActorRole.OPERATOR)),
    ],
    uow: Annotated[InventoryUnitOfWorkPort, Depends(get_inventory_uow)],
    use_case: Annotated[ListInventoryMovementsUseCase, Depends(get_list_movements_use_case)],
) -> list[InventoryMovementResponse]:
    try:
        movements = await use_case.execute(uow, item_id)
    except Exception as exc:
        _raise_http_for_inventory_error(exc)
    return [InventoryMovementResponse.from_snapshot(m) for m in movements]


@router.post(
    "/items/{item_id}/purchases",
    response_model=RecordInventoryMovementResponse,
    status_code=status.HTTP_201_CREATED,
)
async def record_inventory_purchase(
    item_id: UUID,
    payload: RecordInventoryPurchaseRequest,
    response: Response,
    _actor: Annotated[TenantActor, Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER))],
    uow: Annotated[InventoryUnitOfWorkPort, Depends(get_inventory_uow)],
    use_case: Annotated[
        RecordInventoryPurchaseUseCase,
        Depends(get_record_purchase_use_case),
    ],
) -> RecordInventoryMovementResponse:
    try:
        command = RecordInventoryPurchaseCommand(
            item_id=item_id,
            client_event_id=payload.client_event_id,
            quantity=Quantity(payload.quantity),
            unit_cost_cop=MoneyCOP(payload.unit_cost_cop),
            occurred_at=payload.occurred_at,
            notes=payload.notes,
            expected_version=payload.expected_version,
        )
        result = await use_case.execute(uow, command)
    except Exception as exc:
        _raise_http_for_inventory_error(exc)

    if result.idempotent_replay:
        response.status_code = status.HTTP_200_OK

    return RecordInventoryMovementResponse(
        item=InventoryItemResponse.from_snapshot(result.item),
        movement=InventoryMovementResponse.from_snapshot(result.movement),
        idempotent_replay=result.idempotent_replay,
    )


@router.post(
    "/items/{item_id}/consumptions",
    response_model=RecordInventoryMovementResponse,
    status_code=status.HTTP_201_CREATED,
)
async def record_inventory_consumption(
    item_id: UUID,
    payload: RecordInventoryConsumptionRequest,
    response: Response,
    background_tasks: BackgroundTasks,
    actor: Annotated[
        TenantActor,
        Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER, ActorRole.OPERATOR)),
    ],
    uow: Annotated[InventoryUnitOfWorkPort, Depends(get_inventory_uow)],
    use_case: Annotated[
        RecordInventoryConsumptionUseCase,
        Depends(get_record_consumption_use_case),
    ],
    outbox_pump: Annotated[InventoryOutboxPumpPort, Depends(get_outbox_pump)],
) -> RecordInventoryMovementResponse:
    try:
        command = RecordInventoryConsumptionCommand(
            item_id=item_id,
            client_event_id=payload.client_event_id,
            quantity=Quantity(payload.quantity),
            target_lot_id=payload.target_lot_id,
            occurred_at=payload.occurred_at,
            notes=payload.notes,
            expected_version=payload.expected_version,
        )
        result = await use_case.execute(uow, command)
    except Exception as exc:
        _raise_http_for_inventory_error(exc)

    if result.idempotent_replay:
        response.status_code = status.HTTP_200_OK
    else:
        outbox_pump.schedule_post_commit(background_tasks, actor.organization_id)

    return RecordInventoryMovementResponse(
        item=InventoryItemResponse.from_snapshot(result.item),
        movement=InventoryMovementResponse.from_snapshot(result.movement),
        idempotent_replay=result.idempotent_replay,
    )


@router.post(
    "/items/{item_id}/adjustments",
    response_model=RecordInventoryMovementResponse,
    status_code=status.HTTP_201_CREATED,
)
async def record_inventory_adjustment(
    item_id: UUID,
    payload: RecordInventoryAdjustmentRequest,
    response: Response,
    _actor: Annotated[TenantActor, Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER))],
    uow: Annotated[InventoryUnitOfWorkPort, Depends(get_inventory_uow)],
    use_case: Annotated[
        RecordInventoryAdjustmentUseCase,
        Depends(get_record_adjustment_use_case),
    ],
) -> RecordInventoryMovementResponse:
    try:
        command = RecordInventoryAdjustmentCommand(
            item_id=item_id,
            client_event_id=payload.client_event_id,
            quantity_delta=payload.quantity_delta,
            occurred_at=payload.occurred_at,
            unit_cost_cop=(
                MoneyCOP(payload.unit_cost_cop) if payload.unit_cost_cop is not None else None
            ),
            notes=payload.notes,
            expected_version=payload.expected_version,
        )
        result = await use_case.execute(uow, command)
    except Exception as exc:
        _raise_http_for_inventory_error(exc)

    if result.idempotent_replay:
        response.status_code = status.HTTP_200_OK

    return RecordInventoryMovementResponse(
        item=InventoryItemResponse.from_snapshot(result.item),
        movement=InventoryMovementResponse.from_snapshot(result.movement),
        idempotent_replay=result.idempotent_replay,
    )
