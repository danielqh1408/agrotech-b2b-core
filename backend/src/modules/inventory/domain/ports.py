from types import TracebackType
from typing import Protocol, runtime_checkable
from uuid import UUID

from src.modules.inventory.domain.entities import InventoryItem, InventoryMovement
from src.shared.kernel.events import DomainEvent


@runtime_checkable
class InventoryItemRepositoryPort(Protocol):
    async def add(self, item: InventoryItem) -> InventoryItem:
        ...

    async def get_by_id(self, item_id: UUID) -> InventoryItem | None:
        ...

    async def get_by_id_for_update(self, item_id: UUID) -> InventoryItem | None:
        ...

    async def exists_by_sku(self, sku: str) -> bool:
        ...

    async def list_all(self, *, low_stock_only: bool = False) -> list[InventoryItem]:
        ...

    async def update_with_optimistic_lock(
        self,
        item: InventoryItem,
        *,
        expected_version: int,
    ) -> InventoryItem:
        ...


@runtime_checkable
class InventoryMovementRepositoryPort(Protocol):
    async def add(self, movement: InventoryMovement) -> InventoryMovement:
        ...

    async def get_by_client_event_id(
        self,
        client_event_id: UUID,
    ) -> InventoryMovement | None:
        ...

    async def list_by_item_id(self, item_id: UUID) -> list[InventoryMovement]:
        ...


@runtime_checkable
class InventoryOutboxPort(Protocol):
    async def stage(self, event: DomainEvent) -> None:
        ...


@runtime_checkable
class InventoryUnitOfWorkPort(Protocol):
    @property
    def organization_id(self) -> UUID:
        ...

    @property
    def items(self) -> InventoryItemRepositoryPort:
        ...

    @property
    def movements(self) -> InventoryMovementRepositoryPort:
        ...

    @property
    def outbox(self) -> InventoryOutboxPort:
        ...

    async def __aenter__(self) -> "InventoryUnitOfWorkPort":
        ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        ...
