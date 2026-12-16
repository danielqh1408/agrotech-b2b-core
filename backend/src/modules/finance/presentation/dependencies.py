from typing import Annotated

from fastapi import Depends, Request

from src.modules.finance.application.use_cases import (
    CreateCapexAssetUseCase,
    DeactivateCapexAssetUseCase,
    GetLotFinancialSummaryUseCase,
    ListCapexAssetsUseCase,
    ListLotExpensesUseCase,
    RecordLotExpenseUseCase,
    SimulateLotSaleMarginUseCase,
)
from src.modules.finance.domain.ports import FinanceUnitOfWorkPort
from src.modules.finance.infrastructure.container import FinanceContainer
from src.modules.identity.contracts import get_tenant_uow
from src.shared.database import TenantUnitOfWork


def get_finance_container(request: Request) -> FinanceContainer:
    container = getattr(request.app.state, "finance_container", None)
    if not isinstance(container, FinanceContainer):
        raise RuntimeError("finance_container is not configured on app.state")
    return container


def get_finance_uow(
    tenant_uow: Annotated[TenantUnitOfWork, Depends(get_tenant_uow)],
    container: Annotated[FinanceContainer, Depends(get_finance_container)],
) -> FinanceUnitOfWorkPort:
    return container.uow_factory(tenant_uow)


def get_record_expense_use_case(
    container: Annotated[FinanceContainer, Depends(get_finance_container)],
) -> RecordLotExpenseUseCase:
    return container.record_expense


def get_list_expenses_use_case(
    container: Annotated[FinanceContainer, Depends(get_finance_container)],
) -> ListLotExpensesUseCase:
    return container.list_expenses


def get_create_capex_asset_use_case(
    container: Annotated[FinanceContainer, Depends(get_finance_container)],
) -> CreateCapexAssetUseCase:
    return container.create_capex_asset


def get_list_capex_assets_use_case(
    container: Annotated[FinanceContainer, Depends(get_finance_container)],
) -> ListCapexAssetsUseCase:
    return container.list_capex_assets


def get_deactivate_capex_asset_use_case(
    container: Annotated[FinanceContainer, Depends(get_finance_container)],
) -> DeactivateCapexAssetUseCase:
    return container.deactivate_capex_asset


def get_lot_financial_summary_use_case(
    container: Annotated[FinanceContainer, Depends(get_finance_container)],
) -> GetLotFinancialSummaryUseCase:
    return container.get_lot_financial_summary


def get_simulate_lot_sale_margin_use_case(
    container: Annotated[FinanceContainer, Depends(get_finance_container)],
) -> SimulateLotSaleMarginUseCase:
    return container.simulate_lot_sale_margin
