from types import TracebackType
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.inventory.domain.entities import InventoryItem, InventoryMovement
from src.modules.inventory.domain.exceptions import (
    ConcurrencyConflictError,
    DuplicateClientEventError,
    DuplicateInventoryItemError,
    InventoryItemNotFoundError,
)
from src.modules.inventory.domain.ports import (
    InventoryItemRepositoryPort,
    InventoryMovementRepositoryPort,
    InventoryOutboxPort,
    InventoryUnitOfWorkPort,
)
from src.modules.inventory.domain.value_objects import UnitOfMeasure
from src.modules.inventory.infrastructure.models import (
    InventoryItemModel,
    InventoryMovementModel,
)
from src.shared.database import TenantUnitOfWork
from src.shared.kernel.events import DomainEvent
from src.shared.kernel.value_objects import MoneyCOP, Quantity
from src.shared.outbox import OutboxWriter


def _extract_constraint_name(exc: IntegrityError) -> str:
    orig = exc.orig
    for candidate in (orig, getattr(orig, "__cause__", None)):
        name = getattr(candidate, "constraint_name", None)
        if isinstance(name, str) and name:
            return name
    return str(orig) if orig is not None else str(exc)


def _map_item_entity(row: InventoryItemModel) -> InventoryItem:
    return InventoryItem(
        id=row.id,
        organization_id=row.organization_id,
        sku=row.sku,
        name=row.name,
        unit_of_measure=UnitOfMeasure(row.unit_of_measure),
        current_stock=Quantity(row.current_stock),
        avg_unit_cost_cop=MoneyCOP(row.avg_unit_cost_cop),
        min_stock_alert=Quantity(row.min_stock_alert),
        version=row.version,
        created_at=row.created_at,
    )


def _map_movement_entity(row: InventoryMovementModel) -> InventoryMovement:
    return InventoryMovement(
        id=row.id,
        organization_id=row.organization_id,
        item_id=row.item_id,
        client_event_id=row.client_event_id,
        movement_type=row.movement_type,
        quantity_delta=row.quantity_delta,
        unit_cost_cop=MoneyCOP(row.unit_cost_cop),
        total_cost_cop=MoneyCOP.from_total(row.total_cost_cop),
        target_lot_id=row.target_lot_id,
        notes=row.notes,
        occurred_at=row.occurred_at,
        created_at=row.created_at,
    )


class SqlAlchemyInventoryItemRepository:
    def __init__(self, session: AsyncSession, organization_id: UUID) -> None:
        self._session = session
        self._organization_id = organization_id

    async def add(self, item: InventoryItem) -> InventoryItem:
        model = InventoryItemModel(
            id=item.id,
            organization_id=self._organization_id,
            sku=item.sku,
            name=item.name,
            unit_of_measure=item.unit_of_measure.value,
            current_stock=item.current_stock.value,
            avg_unit_cost_cop=item.avg_unit_cost_cop.amount,
            min_stock_alert=item.min_stock_alert.value,
            version=item.version,
            created_at=item.created_at,
        )
        self._session.add(model)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            constraint = _extract_constraint_name(exc)
            if "uq_inventory_items_org_sku" in constraint or "sku" in constraint:
                raise DuplicateInventoryItemError(
                    f"Inventory item SKU '{item.sku}' already exists in this organization"
                ) from exc
            raise
        return item

    async def get_by_id(self, item_id: UUID) -> InventoryItem | None:
        stmt = select(InventoryItemModel).where(
            InventoryItemModel.id == item_id,
            InventoryItemModel.organization_id == self._organization_id,
        )
        row = await self._session.scalar(stmt)
        return _map_item_entity(row) if row is not None else None

    async def get_by_id_for_update(self, item_id: UUID) -> InventoryItem | None:
        stmt = (
            select(InventoryItemModel)
            .where(
                InventoryItemModel.id == item_id,
                InventoryItemModel.organization_id == self._organization_id,
            )
            .with_for_update()
        )
        row = await self._session.scalar(stmt)
        return _map_item_entity(row) if row is not None else None

    async def exists_by_sku(self, sku: str) -> bool:
        stmt = (
            select(InventoryItemModel.id)
            .where(
                InventoryItemModel.organization_id == self._organization_id,
                InventoryItemModel.sku == sku,
            )
            .limit(1)
        )
        return (await self._session.scalar(stmt)) is not None

    async def list_all(self, *, low_stock_only: bool = False) -> list[InventoryItem]:
        stmt = select(InventoryItemModel).where(
            InventoryItemModel.organization_id == self._organization_id
        )
        if low_stock_only:
            stmt = stmt.where(
                InventoryItemModel.current_stock <= InventoryItemModel.min_stock_alert
            )
        stmt = stmt.order_by(InventoryItemModel.name.asc(), InventoryItemModel.sku.asc())
        rows = (await self._session.scalars(stmt)).all()
        return [_map_item_entity(row) for row in rows]

    async def update_with_optimistic_lock(
        self,
        item: InventoryItem,
        *,
        expected_version: int,
    ) -> InventoryItem:
        stmt = (
            update(InventoryItemModel)
            .where(
                InventoryItemModel.id == item.id,
                InventoryItemModel.organization_id == self._organization_id,
                InventoryItemModel.version == expected_version,
            )
            .values(
                current_stock=item.current_stock.value,
                avg_unit_cost_cop=item.avg_unit_cost_cop.amount,
                min_stock_alert=item.min_stock_alert.value,
                version=item.version,
            )
            .returning(InventoryItemModel.id)
        )
        updated_id = await self._session.scalar(stmt)
        if updated_id is None:
            raise ConcurrencyConflictError(
                f"Optimistic lock failed for inventory item '{item.id}' "
                f"at version {expected_version}"
            )
        return item


class SqlAlchemyInventoryMovementRepository:
    def __init__(self, session: AsyncSession, organization_id: UUID) -> None:
        self._session = session
        self._organization_id = organization_id

    async def add(self, movement: InventoryMovement) -> InventoryMovement:
        model = InventoryMovementModel(
            id=movement.id,
            organization_id=self._organization_id,
            item_id=movement.item_id,
            client_event_id=movement.client_event_id,
            movement_type=movement.movement_type,
            quantity_delta=movement.quantity_delta,
            unit_cost_cop=movement.unit_cost_cop.amount,
            total_cost_cop=movement.total_cost_cop.to_total_cop(),
            target_lot_id=movement.target_lot_id,
            notes=movement.notes,
            occurred_at=movement.occurred_at,
            created_at=movement.created_at,
        )
        self._session.add(model)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            constraint = _extract_constraint_name(exc)
            if (
                "uq_inventory_movements_org_client_event" in constraint
                or "client_event_id" in constraint
            ):
                raise DuplicateClientEventError(
                    f"client_event_id '{movement.client_event_id}' was already recorded"
                ) from exc
            if "fk_inventory_movements_item_id" in constraint:
                raise InventoryItemNotFoundError(
                    f"Inventory item '{movement.item_id}' was not found"
                ) from exc
            raise
        return movement

    async def get_by_client_event_id(
        self,
        client_event_id: UUID,
    ) -> InventoryMovement | None:
        stmt = select(InventoryMovementModel).where(
            InventoryMovementModel.organization_id == self._organization_id,
            InventoryMovementModel.client_event_id == client_event_id,
        )
        row = await self._session.scalar(stmt)
        return _map_movement_entity(row) if row is not None else None

    async def list_by_item_id(self, item_id: UUID) -> list[InventoryMovement]:
        stmt = (
            select(InventoryMovementModel)
            .where(
                InventoryMovementModel.organization_id == self._organization_id,
                InventoryMovementModel.item_id == item_id,
            )
            .order_by(
                InventoryMovementModel.occurred_at.asc(),
                InventoryMovementModel.created_at.asc(),
                InventoryMovementModel.id.asc(),
            )
        )
        rows = (await self._session.scalars(stmt)).all()
        return [_map_movement_entity(row) for row in rows]


class SqlAlchemyInventoryOutboxAdapter:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def stage(self, event: DomainEvent) -> None:
        await OutboxWriter.stage(self._session, event)


class SqlAlchemyInventoryUnitOfWork:
    def __init__(self, tenant_uow: TenantUnitOfWork) -> None:
        self._tenant_uow = tenant_uow
        self._items: InventoryItemRepositoryPort | None = None
        self._movements: InventoryMovementRepositoryPort | None = None
        self._outbox: InventoryOutboxPort | None = None

    @property
    def organization_id(self) -> UUID:
        return self._tenant_uow.organization_id

    @property
    def items(self) -> InventoryItemRepositoryPort:
        if self._items is None:
            raise RuntimeError("InventoryUnitOfWork is not active")
        return self._items

    @property
    def movements(self) -> InventoryMovementRepositoryPort:
        if self._movements is None:
            raise RuntimeError("InventoryUnitOfWork is not active")
        return self._movements

    @property
    def outbox(self) -> InventoryOutboxPort:
        if self._outbox is None:
            raise RuntimeError("InventoryUnitOfWork is not active")
        return self._outbox

    async def __aenter__(self) -> InventoryUnitOfWorkPort:
        session = await self._tenant_uow.__aenter__()
        org_id = self._tenant_uow.organization_id
        self._items = SqlAlchemyInventoryItemRepository(session, org_id)
        self._movements = SqlAlchemyInventoryMovementRepository(session, org_id)
        self._outbox = SqlAlchemyInventoryOutboxAdapter(session)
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
            self._items = None
            self._movements = None
            self._outbox = None
