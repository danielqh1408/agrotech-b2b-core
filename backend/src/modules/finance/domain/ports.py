from datetime import date
from types import TracebackType
from typing import Protocol
from uuid import UUID

from src.modules.finance.domain.entities import CapexAsset, LotExpense
from src.modules.finance.domain.enums import ExpenseCategory


class LotExpenseRepositoryPort(Protocol):
    async def add(self, expense: LotExpense) -> LotExpense:
        ...

    async def get_by_id(self, expense_id: UUID) -> LotExpense | None:
        ...

    async def get_by_client_event_id(
        self,
        client_event_id: UUID,
    ) -> LotExpense | None:
        ...

    async def get_by_source_event_id(
        self,
        source_event_id: UUID,
    ) -> LotExpense | None:
        ...

    async def list_by_lot_id(
        self,
        lot_id: UUID,
        *,
        category: ExpenseCategory | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> list[LotExpense]:
        ...


class CapexAssetRepositoryPort(Protocol):
    async def add(self, asset: CapexAsset) -> CapexAsset:
        ...

    async def get_by_id(self, asset_id: UUID) -> CapexAsset | None:
        ...

    async def get_by_id_for_update(self, asset_id: UUID) -> CapexAsset | None:
        ...

    async def list_all(
        self,
        *,
        target_lot_id: UUID | None = None,
    ) -> list[CapexAsset]:
        ...

    async def delete_with_optimistic_lock(
        self,
        asset_id: UUID,
        *,
        expected_version: int,
    ) -> None:
        ...


class FinanceUnitOfWorkPort(Protocol):
    @property
    def organization_id(self) -> UUID:
        ...

    @property
    def expenses(self) -> LotExpenseRepositoryPort:
        ...

    @property
    def capex_assets(self) -> CapexAssetRepositoryPort:
        ...

    async def __aenter__(self) -> "FinanceUnitOfWorkPort":
        ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        ...
