from datetime import date
from decimal import Decimal
from typing import Annotated, NoReturn
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status

from src.modules.finance.application.dtos import (
    CreateCapexAssetCommand,
    DeactivateCapexAssetCommand,
    GetLotFinancialSummaryQuery,
    ListCapexAssetsQuery,
    ListLotExpensesQuery,
    RecordLotExpenseCommand,
    SimulateLotSaleMarginCommand,
)
from src.modules.finance.application.use_cases import (
    CreateCapexAssetUseCase,
    DeactivateCapexAssetUseCase,
    GetLotFinancialSummaryUseCase,
    ListCapexAssetsUseCase,
    ListLotExpensesUseCase,
    RecordLotExpenseUseCase,
    SimulateLotSaleMarginUseCase,
)
from src.modules.finance.domain.enums import ExpenseCategory
from src.modules.finance.domain.exceptions import (
    ConcurrencyConflictError,
    FinanceConflictError,
    FinanceNotFoundError,
    FinanceValidationError,
)
from src.modules.finance.domain.ports import FinanceUnitOfWorkPort
from src.modules.finance.presentation.dependencies import (
    get_create_capex_asset_use_case,
    get_deactivate_capex_asset_use_case,
    get_finance_uow,
    get_list_capex_assets_use_case,
    get_list_expenses_use_case,
    get_lot_financial_summary_use_case,
    get_record_expense_use_case,
    get_simulate_lot_sale_margin_use_case,
)
from src.modules.finance.presentation.schemas import (
    CapexAssetResponse,
    CreateCapexAssetRequest,
    DeactivateCapexAssetRequest,
    LotExpenseResponse,
    LotFinancialSummaryResponse,
    LotMarginSimulationResponse,
    RecordLotExpenseRequest,
    RecordLotExpenseResponse,
    SimulateLotMarginRequest,
    StrictDecimal,
)
from src.modules.identity.contracts import ActorRole, TenantActor, require_roles
from src.shared.kernel.errors import InvariantViolationError
from src.shared.kernel.value_objects import MoneyCOP, WeightKg

router = APIRouter(prefix="/api/v1/finance", tags=["finance"])


def _raise_http_for_finance_error(exc: Exception) -> NoReturn:
    if isinstance(exc, FinanceNotFoundError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    if isinstance(exc, (FinanceConflictError, ConcurrencyConflictError)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    if isinstance(
        exc,
        (FinanceValidationError, InvariantViolationError, TypeError, ValueError),
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    raise exc


@router.post(
    "/expenses",
    response_model=RecordLotExpenseResponse,
    status_code=status.HTTP_201_CREATED,
)
async def record_lot_expense(
    payload: RecordLotExpenseRequest,
    response: Response,
    _actor: Annotated[
        TenantActor,
        Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER, ActorRole.OPERATOR)),
    ],
    uow: Annotated[FinanceUnitOfWorkPort, Depends(get_finance_uow)],
    use_case: Annotated[RecordLotExpenseUseCase, Depends(get_record_expense_use_case)],
) -> RecordLotExpenseResponse:
    try:
        command = RecordLotExpenseCommand(
            lot_id=payload.lot_id,
            client_event_id=payload.client_event_id,
            category=payload.category,
            amount_cop=MoneyCOP(payload.amount_cop),
            labor_hours=payload.labor_hours,
            description=payload.description,
            incurred_on=payload.incurred_on,
        )
        result = await use_case.execute(uow, command)
    except Exception as exc:
        _raise_http_for_finance_error(exc)

    if result.idempotent_replay:
        response.status_code = status.HTTP_200_OK

    return RecordLotExpenseResponse(
        expense=LotExpenseResponse.from_snapshot(result.expense),
        idempotent_replay=result.idempotent_replay,
    )


@router.get(
    "/lots/{lot_id}/expenses",
    response_model=list[LotExpenseResponse],
    status_code=status.HTTP_200_OK,
)
async def list_lot_expenses(
    lot_id: UUID,
    _actor: Annotated[
        TenantActor,
        Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER, ActorRole.OPERATOR)),
    ],
    uow: Annotated[FinanceUnitOfWorkPort, Depends(get_finance_uow)],
    use_case: Annotated[ListLotExpensesUseCase, Depends(get_list_expenses_use_case)],
    category: Annotated[ExpenseCategory | None, Query()] = None,
    from_date: Annotated[date | None, Query()] = None,
    to_date: Annotated[date | None, Query()] = None,
) -> list[LotExpenseResponse]:
    try:
        expenses = await use_case.execute(
            uow,
            ListLotExpensesQuery(
                lot_id=lot_id,
                category=category,
                from_date=from_date,
                to_date=to_date,
            ),
        )
    except Exception as exc:
        _raise_http_for_finance_error(exc)
    return [LotExpenseResponse.from_snapshot(item) for item in expenses]


@router.post(
    "/capex-assets",
    response_model=CapexAssetResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_capex_asset(
    payload: CreateCapexAssetRequest,
    _actor: Annotated[TenantActor, Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER))],
    uow: Annotated[FinanceUnitOfWorkPort, Depends(get_finance_uow)],
    use_case: Annotated[CreateCapexAssetUseCase, Depends(get_create_capex_asset_use_case)],
) -> CapexAssetResponse:
    try:
        command = CreateCapexAssetCommand(
            name=payload.name,
            initial_cost_cop=MoneyCOP(payload.initial_cost_cop),
            useful_life_months=payload.useful_life_months,
            start_date=payload.start_date,
            allocation_method=payload.allocation_method,
            target_lot_id=payload.target_lot_id,
        )
        snapshot = await use_case.execute(uow, command)
    except Exception as exc:
        _raise_http_for_finance_error(exc)
    return CapexAssetResponse.from_snapshot(snapshot)


@router.get(
    "/capex-assets",
    response_model=list[CapexAssetResponse],
    status_code=status.HTTP_200_OK,
)
async def list_capex_assets(
    _actor: Annotated[
        TenantActor,
        Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER, ActorRole.OPERATOR)),
    ],
    uow: Annotated[FinanceUnitOfWorkPort, Depends(get_finance_uow)],
    use_case: Annotated[ListCapexAssetsUseCase, Depends(get_list_capex_assets_use_case)],
    target_lot_id: Annotated[UUID | None, Query()] = None,
) -> list[CapexAssetResponse]:
    snapshots = await use_case.execute(
        uow,
        ListCapexAssetsQuery(target_lot_id=target_lot_id),
    )
    return [CapexAssetResponse.from_snapshot(item) for item in snapshots]


@router.post(
    "/capex-assets/{asset_id}/deactivate",
    response_model=CapexAssetResponse,
    status_code=status.HTTP_200_OK,
)
async def deactivate_capex_asset(
    asset_id: UUID,
    _actor: Annotated[TenantActor, Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER))],
    uow: Annotated[FinanceUnitOfWorkPort, Depends(get_finance_uow)],
    use_case: Annotated[
        DeactivateCapexAssetUseCase,
        Depends(get_deactivate_capex_asset_use_case),
    ],
    payload: Annotated[DeactivateCapexAssetRequest | None, Body()] = None,
) -> CapexAssetResponse:
    resolved_payload = payload or DeactivateCapexAssetRequest()
    try:
        snapshot = await use_case.execute(
            uow,
            DeactivateCapexAssetCommand(
                asset_id=asset_id,
                expected_version=resolved_payload.expected_version,
            ),
        )
    except Exception as exc:
        _raise_http_for_finance_error(exc)
    return CapexAssetResponse.from_snapshot(snapshot)


@router.get(
    "/lots/{lot_id}/summary",
    response_model=LotFinancialSummaryResponse,
    status_code=status.HTTP_200_OK,
)
async def get_lot_financial_summary(
    lot_id: UUID,
    _actor: Annotated[
        TenantActor,
        Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER, ActorRole.OPERATOR)),
    ],
    uow: Annotated[FinanceUnitOfWorkPort, Depends(get_finance_uow)],
    use_case: Annotated[
        GetLotFinancialSummaryUseCase,
        Depends(get_lot_financial_summary_use_case),
    ],
    as_of_date: Annotated[date | None, Query()] = None,
    target_sale_weight_kg: Annotated[StrictDecimal | None, Query(gt=Decimal("0"))] = None,
) -> LotFinancialSummaryResponse:
    try:
        snapshot = await use_case.execute(
            uow,
            GetLotFinancialSummaryQuery(
                lot_id=lot_id,
                as_of_date=as_of_date,
                target_sale_weight_kg=(
                    WeightKg(target_sale_weight_kg)
                    if target_sale_weight_kg is not None
                    else None
                ),
            ),
        )
    except Exception as exc:
        _raise_http_for_finance_error(exc)
    return LotFinancialSummaryResponse.from_snapshot(snapshot)


@router.post(
    "/lots/{lot_id}/simulate-margin",
    response_model=LotMarginSimulationResponse,
    status_code=status.HTTP_200_OK,
)
async def simulate_lot_sale_margin(
    lot_id: UUID,
    payload: SimulateLotMarginRequest,
    _actor: Annotated[
        TenantActor,
        Depends(require_roles(ActorRole.OWNER, ActorRole.MANAGER, ActorRole.OPERATOR)),
    ],
    uow: Annotated[FinanceUnitOfWorkPort, Depends(get_finance_uow)],
    use_case: Annotated[
        SimulateLotSaleMarginUseCase,
        Depends(get_simulate_lot_sale_margin_use_case),
    ],
) -> LotMarginSimulationResponse:
    try:
        snapshot = await use_case.execute(
            uow,
            SimulateLotSaleMarginCommand(
                lot_id=lot_id,
                simulated_unit_price_cop=MoneyCOP(payload.simulated_unit_price_cop),
                basis=payload.basis,
                as_of_date=payload.as_of_date,
                target_sale_weight_kg=(
                    WeightKg(payload.target_sale_weight_kg)
                    if payload.target_sale_weight_kg is not None
                    else None
                ),
            ),
        )
    except Exception as exc:
        _raise_http_for_finance_error(exc)
    return LotMarginSimulationResponse.from_snapshot(snapshot)
