from collections.abc import Callable
from dataclasses import dataclass

from src.modules.finance.application.use_cases import (
    CreateCapexAssetUseCase,
    DeactivateCapexAssetUseCase,
    GetLotFinancialSummaryUseCase,
    HandleInventoryConsumedEventUseCase,
    ListCapexAssetsUseCase,
    ListLotExpensesUseCase,
    RecordLotExpenseUseCase,
    SimulateLotSaleMarginUseCase,
)
from src.modules.finance.contracts.ports import FinanceQueryPort
from src.modules.finance.domain.ports import FinanceUnitOfWorkPort
from src.modules.finance.infrastructure.outbox_handlers import (
    build_inventory_consumed_outbox_handler,
)
from src.modules.finance.infrastructure.query_adapter import SqlAlchemyFinanceQueryAdapter
from src.modules.finance.infrastructure.repository import SqlAlchemyFinanceUnitOfWork
from src.modules.production.contracts import ProductionQueryPort
from src.shared.database import TenantUnitOfWork
from src.shared.outbox.registry import OutboxHandler

FinanceUoWFactory = Callable[[TenantUnitOfWork], FinanceUnitOfWorkPort]


def default_finance_uow_factory(tenant_uow: TenantUnitOfWork) -> FinanceUnitOfWorkPort:
    return SqlAlchemyFinanceUnitOfWork(tenant_uow)


@dataclass(frozen=True, slots=True)
class FinanceContainer:
    uow_factory: FinanceUoWFactory
    query_port: FinanceQueryPort
    record_expense: RecordLotExpenseUseCase
    list_expenses: ListLotExpensesUseCase
    create_capex_asset: CreateCapexAssetUseCase
    list_capex_assets: ListCapexAssetsUseCase
    deactivate_capex_asset: DeactivateCapexAssetUseCase
    handle_inventory_consumed: HandleInventoryConsumedEventUseCase
    get_lot_financial_summary: GetLotFinancialSummaryUseCase
    simulate_lot_sale_margin: SimulateLotSaleMarginUseCase
    inventory_consumed_handler: OutboxHandler


def build_finance_container(
    *,
    production_query_port: ProductionQueryPort,
    uow_factory: FinanceUoWFactory | None = None,
    query_port: FinanceQueryPort | None = None,
) -> FinanceContainer:
    resolved_uow_factory = uow_factory or default_finance_uow_factory
    resolved_query_port = query_port or SqlAlchemyFinanceQueryAdapter(
        production_query_port=production_query_port
    )
    handle_inventory_consumed = HandleInventoryConsumedEventUseCase()
    return FinanceContainer(
        uow_factory=resolved_uow_factory,
        query_port=resolved_query_port,
        record_expense=RecordLotExpenseUseCase(production_query=production_query_port),
        list_expenses=ListLotExpensesUseCase(production_query=production_query_port),
        create_capex_asset=CreateCapexAssetUseCase(production_query=production_query_port),
        list_capex_assets=ListCapexAssetsUseCase(),
        deactivate_capex_asset=DeactivateCapexAssetUseCase(),
        handle_inventory_consumed=handle_inventory_consumed,
        get_lot_financial_summary=GetLotFinancialSummaryUseCase(
            production_query=production_query_port
        ),
        simulate_lot_sale_margin=SimulateLotSaleMarginUseCase(
            production_query=production_query_port
        ),
        inventory_consumed_handler=build_inventory_consumed_outbox_handler(
            handle_inventory_consumed
        ),
    )
