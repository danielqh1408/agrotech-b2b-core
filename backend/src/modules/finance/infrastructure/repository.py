from datetime import date
from types import TracebackType
from uuid import UUID

from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.finance.domain.entities import CapexAsset, LotExpense
from src.modules.finance.domain.enums import ExpenseCategory
from src.modules.finance.domain.exceptions import (
    ConcurrencyConflictError,
    DuplicateClientEventError,
    DuplicateSourceEventError,
)
from src.modules.finance.domain.ports import (
    CapexAssetRepositoryPort,
    FinanceUnitOfWorkPort,
    LotExpenseRepositoryPort,
)
from src.modules.finance.infrastructure.models import CapexAssetModel, LotExpenseModel
from src.shared.database import TenantUnitOfWork
from src.shared.kernel.value_objects import MoneyCOP


def _extract_constraint_name(exc: IntegrityError) -> str:
    orig = exc.orig
    for candidate in (orig, getattr(orig, "__cause__", None)):
        name = getattr(candidate, "constraint_name", None)
        if isinstance(name, str) and name:
            return name
    return str(orig) if orig is not None else str(exc)


def _map_expense_entity(row: LotExpenseModel) -> LotExpense:
    return LotExpense(
        id=row.id,
        organization_id=row.organization_id,
        lot_id=row.lot_id,
        client_event_id=row.client_event_id,
        source_event_id=row.source_event_id,
        category=row.category,
        amount_cop=MoneyCOP.from_total(row.amount_cop),
        labor_hours=row.labor_hours,
        description=row.description,
        incurred_on=row.incurred_on,
        created_at=row.created_at,
    )


def _map_capex_entity(row: CapexAssetModel) -> CapexAsset:
    return CapexAsset(
        id=row.id,
        organization_id=row.organization_id,
        name=row.name,
        initial_cost_cop=MoneyCOP.from_total(row.initial_cost_cop),
        useful_life_months=row.useful_life_months,
        start_date=row.start_date,
        allocation_method=row.allocation_method,
        target_lot_id=row.target_lot_id,
        version=row.version,
        created_at=row.created_at,
        is_active=True,
    )


class SqlAlchemyLotExpenseRepository:
    def __init__(self, session: AsyncSession, organization_id: UUID) -> None:
        self._session = session
        self._organization_id = organization_id

    async def add(self, expense: LotExpense) -> LotExpense:
        model = LotExpenseModel(
            id=expense.id,
            organization_id=self._organization_id,
            lot_id=expense.lot_id,
            client_event_id=expense.client_event_id,
            source_event_id=expense.source_event_id,
            category=expense.category,
            amount_cop=expense.amount_cop.to_total_cop(),
            labor_hours=expense.labor_hours,
            description=expense.description,
            incurred_on=expense.incurred_on,
            created_at=expense.created_at,
        )
        self._session.add(model)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            constraint = _extract_constraint_name(exc)
            if "uq_lot_expenses_org_source_event" in constraint or "source_event_id" in constraint:
                raise DuplicateSourceEventError(
                    f"source_event_id '{expense.source_event_id}' was already recorded"
                ) from exc
            if "uq_lot_expenses_org_client_event" in constraint or "client_event_id" in constraint:
                raise DuplicateClientEventError(
                    f"client_event_id '{expense.client_event_id}' was already recorded"
                ) from exc
            raise
        return expense

    async def get_by_id(self, expense_id: UUID) -> LotExpense | None:
        stmt = select(LotExpenseModel).where(
            LotExpenseModel.id == expense_id,
            LotExpenseModel.organization_id == self._organization_id,
        )
        row = await self._session.scalar(stmt)
        return _map_expense_entity(row) if row is not None else None

    async def get_by_client_event_id(
        self,
        client_event_id: UUID,
    ) -> LotExpense | None:
        stmt = select(LotExpenseModel).where(
            LotExpenseModel.organization_id == self._organization_id,
            LotExpenseModel.client_event_id == client_event_id,
        )
        row = await self._session.scalar(stmt)
        return _map_expense_entity(row) if row is not None else None

    async def get_by_source_event_id(
        self,
        source_event_id: UUID,
    ) -> LotExpense | None:
        stmt = select(LotExpenseModel).where(
            LotExpenseModel.organization_id == self._organization_id,
            LotExpenseModel.source_event_id == source_event_id,
        )
        row = await self._session.scalar(stmt)
        return _map_expense_entity(row) if row is not None else None

    async def list_by_lot_id(
        self,
        lot_id: UUID,
        *,
        category: ExpenseCategory | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> list[LotExpense]:
        stmt = select(LotExpenseModel).where(
            LotExpenseModel.organization_id == self._organization_id,
            LotExpenseModel.lot_id == lot_id,
        )
        if category is not None:
            stmt = stmt.where(LotExpenseModel.category == category)
        if from_date is not None:
            stmt = stmt.where(LotExpenseModel.incurred_on >= from_date)
        if to_date is not None:
            stmt = stmt.where(LotExpenseModel.incurred_on <= to_date)
        stmt = stmt.order_by(
            LotExpenseModel.incurred_on.asc(),
            LotExpenseModel.created_at.asc(),
            LotExpenseModel.id.asc(),
        )
        rows = (await self._session.scalars(stmt)).all()
        return [_map_expense_entity(row) for row in rows]


class SqlAlchemyCapexAssetRepository:
    def __init__(self, session: AsyncSession, organization_id: UUID) -> None:
        self._session = session
        self._organization_id = organization_id

    async def add(self, asset: CapexAsset) -> CapexAsset:
        model = CapexAssetModel(
            id=asset.id,
            organization_id=self._organization_id,
            name=asset.name,
            initial_cost_cop=asset.initial_cost_cop.to_total_cop(),
            useful_life_months=asset.useful_life_months,
            start_date=asset.start_date,
            allocation_method=asset.allocation_method,
            target_lot_id=asset.target_lot_id,
            version=asset.version,
            created_at=asset.created_at,
        )
        self._session.add(model)
        await self._session.flush()
        return asset

    async def get_by_id(self, asset_id: UUID) -> CapexAsset | None:
        stmt = select(CapexAssetModel).where(
            CapexAssetModel.id == asset_id,
            CapexAssetModel.organization_id == self._organization_id,
        )
        row = await self._session.scalar(stmt)
        return _map_capex_entity(row) if row is not None else None

    async def get_by_id_for_update(self, asset_id: UUID) -> CapexAsset | None:
        stmt = (
            select(CapexAssetModel)
            .where(
                CapexAssetModel.id == asset_id,
                CapexAssetModel.organization_id == self._organization_id,
            )
            .with_for_update()
        )
        row = await self._session.scalar(stmt)
        return _map_capex_entity(row) if row is not None else None

    async def list_all(
        self,
        *,
        target_lot_id: UUID | None = None,
    ) -> list[CapexAsset]:
        stmt = select(CapexAssetModel).where(
            CapexAssetModel.organization_id == self._organization_id
        )
        if target_lot_id is not None:
            stmt = stmt.where(CapexAssetModel.target_lot_id == target_lot_id)
        stmt = stmt.order_by(
            CapexAssetModel.start_date.asc(),
            CapexAssetModel.created_at.asc(),
            CapexAssetModel.id.asc(),
        )
        rows = (await self._session.scalars(stmt)).all()
        return [_map_capex_entity(row) for row in rows]

    async def delete_with_optimistic_lock(
        self,
        asset_id: UUID,
        *,
        expected_version: int,
    ) -> None:
        stmt = (
            delete(CapexAssetModel)
            .where(
                CapexAssetModel.id == asset_id,
                CapexAssetModel.organization_id == self._organization_id,
                CapexAssetModel.version == expected_version,
            )
            .returning(CapexAssetModel.id)
        )
        deleted_id = await self._session.scalar(stmt)
        if deleted_id is None:
            raise ConcurrencyConflictError(
                f"Optimistic lock failed for CAPEX asset '{asset_id}' "
                f"at version {expected_version}"
            )


class SqlAlchemyFinanceUnitOfWork:
    def __init__(self, tenant_uow: TenantUnitOfWork) -> None:
        self._tenant_uow = tenant_uow
        self._expenses: LotExpenseRepositoryPort | None = None
        self._capex_assets: CapexAssetRepositoryPort | None = None

    @property
    def organization_id(self) -> UUID:
        return self._tenant_uow.organization_id

    @property
    def expenses(self) -> LotExpenseRepositoryPort:
        if self._expenses is None:
            raise RuntimeError("FinanceUnitOfWork is not active")
        return self._expenses

    @property
    def capex_assets(self) -> CapexAssetRepositoryPort:
        if self._capex_assets is None:
            raise RuntimeError("FinanceUnitOfWork is not active")
        return self._capex_assets

    async def __aenter__(self) -> FinanceUnitOfWorkPort:
        session = await self._tenant_uow.__aenter__()
        org_id = self._tenant_uow.organization_id
        self._expenses = SqlAlchemyLotExpenseRepository(session, org_id)
        self._capex_assets = SqlAlchemyCapexAssetRepository(session, org_id)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        try:
            await self._tenant_uow.__aexit__(exc_type, exc_val, exc_tb)
        finally:
            self._expenses = None
            self._capex_assets = None


class SqlAlchemySessionFinanceUnitOfWork:
    def __init__(self, session: AsyncSession, organization_id: UUID) -> None:
        if not isinstance(organization_id, UUID):
            raise TypeError("organization_id must be a UUID instance")
        self._session = session
        self._organization_id = organization_id
        self._expenses: LotExpenseRepositoryPort | None = None
        self._capex_assets: CapexAssetRepositoryPort | None = None

    @property
    def organization_id(self) -> UUID:
        return self._organization_id

    @property
    def expenses(self) -> LotExpenseRepositoryPort:
        if self._expenses is None:
            raise RuntimeError("SessionFinanceUnitOfWork is not active")
        return self._expenses

    @property
    def capex_assets(self) -> CapexAssetRepositoryPort:
        if self._capex_assets is None:
            raise RuntimeError("SessionFinanceUnitOfWork is not active")
        return self._capex_assets

    async def __aenter__(self) -> FinanceUnitOfWorkPort:
        await self._session.execute(
            text(f"SET LOCAL app.current_organization_id = '{self._organization_id}'")
        )
        self._expenses = SqlAlchemyLotExpenseRepository(
            self._session,
            self._organization_id,
        )
        self._capex_assets = SqlAlchemyCapexAssetRepository(
            self._session,
            self._organization_id,
        )
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        try:
            if exc_type is None:
                await self._session.flush()
        finally:
            self._expenses = None
            self._capex_assets = None
