from datetime import date
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.finance.application.dtos import GetLotFinancialSummaryQuery
from src.modules.finance.application.use_cases import GetLotFinancialSummaryUseCase
from src.modules.finance.contracts.dtos import (
    LotCostSummaryDTO,
    LotFinancialSummarySnapshot,
)
from src.modules.finance.domain.exceptions import TargetLotNotFoundError
from src.modules.finance.infrastructure.repository import SqlAlchemyFinanceUnitOfWork
from src.modules.production.contracts import ProductionQueryPort
from src.shared.database import TenantUnitOfWork
from src.shared.kernel.value_objects import WeightKg


class SqlAlchemyFinanceQueryAdapter:
    def __init__(
        self,
        production_query_port: ProductionQueryPort,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self._production_query = production_query_port
        self._session_factory = session_factory
        self._summary_use_case = GetLotFinancialSummaryUseCase(production_query_port)

    def _open_uow(self, organization_id: UUID) -> SqlAlchemyFinanceUnitOfWork:
        tenant_uow = TenantUnitOfWork(
            organization_id=organization_id,
            session_factory=self._session_factory,
        )
        return SqlAlchemyFinanceUnitOfWork(tenant_uow)

    async def get_lot_cost_summary(
        self,
        organization_id: UUID,
        lot_id: UUID,
    ) -> LotCostSummaryDTO | None:
        summary = await self.get_lot_financial_summary(organization_id, lot_id)
        if summary is None:
            return None
        direct_expenses = (
            summary.direct_expenses_non_inventory_cop
            + summary.inventory_consumption_expenses_cop
        ).as_total()
        return LotCostSummaryDTO(
            organization_id=summary.organization_id,
            lot_id=summary.lot_id,
            direct_expenses=direct_expenses,
            allocated_capex=summary.capex_amortization_cop,
            total_cumulative_cost=summary.total_cost_cop,
        )

    async def get_lot_financial_summary(
        self,
        organization_id: UUID,
        lot_id: UUID,
        *,
        as_of_date: date | None = None,
        target_sale_weight_kg: WeightKg | None = None,
    ) -> LotFinancialSummarySnapshot | None:
        uow = self._open_uow(organization_id)
        try:
            return await self._summary_use_case.execute(
                uow,
                GetLotFinancialSummaryQuery(
                    lot_id=lot_id,
                    as_of_date=as_of_date,
                    target_sale_weight_kg=target_sale_weight_kg,
                ),
            )
        except TargetLotNotFoundError:
            return None
