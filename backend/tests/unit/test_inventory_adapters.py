from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, cast
from uuid import uuid4

import pytest
from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import ENUM as PG_ENUM
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.inventory.contracts import InventoryQueryPort
from src.modules.inventory.domain import (
    ConcurrencyConflictError,
    DuplicateClientEventError,
    DuplicateInventoryItemError,
    InventoryItem,
    InventoryItemNotFoundError,
    InventoryMovement,
    InventoryMovementType,
    UnitOfMeasure,
)
from src.modules.inventory.infrastructure.models import (
    InventoryItemModel,
    InventoryMovementModel,
)
from src.modules.inventory.infrastructure.query_adapter import SqlAlchemyInventoryQueryAdapter
from src.modules.inventory.infrastructure.repository import (
    SqlAlchemyInventoryItemRepository,
    SqlAlchemyInventoryMovementRepository,
)
from src.shared.kernel.value_objects import MoneyCOP, Quantity


class _FakeConstraintOrigError(Exception):
    def __init__(self, constraint_name: str) -> None:
        super().__init__(constraint_name)
        self.constraint_name = constraint_name


class _FakeSession:
    def __init__(
        self,
        *,
        scalar_result: Any = None,
        integrity_constraint: str | None = None,
    ) -> None:
        self._scalar_result = scalar_result
        self._integrity_constraint = integrity_constraint

    def add(self, _obj: Any) -> None:
        return None

    async def flush(self) -> None:
        if self._integrity_constraint is not None:
            raise IntegrityError(
                statement="INSERT",
                params={},
                orig=_FakeConstraintOrigError(self._integrity_constraint),
            )

    async def scalar(self, _stmt: Any) -> Any:
        return self._scalar_result


def test_inventory_orm_models_align_with_migration_001() -> None:
    item_table = InventoryItemModel.__table__
    movement_table = InventoryMovementModel.__table__

    assert item_table.schema == "inventory"
    assert movement_table.schema == "inventory"

    movement_enum = cast(
        PG_ENUM,
        InventoryMovementModel.movement_type.property.columns[0].type,
    )
    assert (movement_enum.name, movement_enum.schema, movement_enum.create_type) == (
        "inventory_movement_type_enum",
        "inventory",
        False,
    )

    item_checks = {c.name for c in item_table.constraints if isinstance(c, CheckConstraint)}
    item_uniques = {c.name for c in item_table.constraints if isinstance(c, UniqueConstraint)}
    assert "ck_inventory_items_non_negative_balances" in item_checks
    assert "uq_inventory_items_org_sku" in item_uniques

    movement_checks = {
        c.name for c in movement_table.constraints if isinstance(c, CheckConstraint)
    }
    movement_uniques = {
        c.name for c in movement_table.constraints if isinstance(c, UniqueConstraint)
    }
    assert "ck_inventory_movements_consumption_target_lot" in movement_checks
    assert "uq_inventory_movements_org_client_event" in movement_uniques
    assert len(movement_table.foreign_keys) == 1
    fk = next(iter(movement_table.foreign_keys))
    assert fk.target_fullname == "inventory.inventory_items.id"


async def test_item_repository_translates_duplicate_sku_and_optimistic_lock() -> None:
    org_id = uuid4()
    item = InventoryItem.create(
        item_id=uuid4(),
        organization_id=org_id,
        sku="VAC-AFT",
        name="Vacuna Aftosa",
        unit_of_measure=UnitOfMeasure("DOSE"),
    )

    dup_repo = SqlAlchemyInventoryItemRepository(
        cast(AsyncSession, _FakeSession(integrity_constraint="uq_inventory_items_org_sku")),
        org_id,
    )
    with pytest.raises(DuplicateInventoryItemError):
        await dup_repo.add(item)

    lock_repo = SqlAlchemyInventoryItemRepository(
        cast(AsyncSession, _FakeSession(scalar_result=None)),
        org_id,
    )
    with pytest.raises(ConcurrencyConflictError):
        await lock_repo.update_with_optimistic_lock(item, expected_version=1)


async def test_movement_repository_translates_integrity_errors() -> None:
    org_id = uuid4()
    now = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
    movement = InventoryMovement(
        id=uuid4(),
        organization_id=org_id,
        item_id=uuid4(),
        client_event_id=uuid4(),
        movement_type=InventoryMovementType.PURCHASE,
        quantity_delta=Decimal("10.0000"),
        unit_cost_cop=MoneyCOP(Decimal("1500.0000")),
        total_cost_cop=MoneyCOP.from_total(Decimal("15000.00")),
        target_lot_id=None,
        notes=None,
        occurred_at=now,
        created_at=now,
    )

    dup_repo = SqlAlchemyInventoryMovementRepository(
        cast(
            AsyncSession,
            _FakeSession(integrity_constraint="uq_inventory_movements_org_client_event"),
        ),
        org_id,
    )
    with pytest.raises(DuplicateClientEventError):
        await dup_repo.add(movement)

    missing_item_repo = SqlAlchemyInventoryMovementRepository(
        cast(
            AsyncSession,
            _FakeSession(integrity_constraint="fk_inventory_movements_item_id"),
        ),
        org_id,
    )
    with pytest.raises(InventoryItemNotFoundError):
        await missing_item_repo.add(movement)


def test_query_adapter_satisfies_inventory_query_port() -> None:
    adapter = SqlAlchemyInventoryQueryAdapter()
    assert isinstance(adapter, InventoryQueryPort)
    assert Quantity.zero().is_zero()
