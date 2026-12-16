from src.shared.kernel.errors import (
    ConcurrencyConflictError,
    DomainError,
    InvariantViolationError,
)


class InventoryError(DomainError):
    pass


class InvalidInventoryOperationError(InventoryError, InvariantViolationError):
    pass


class InventoryNotFoundError(InventoryError):
    pass


class InventoryItemNotFoundError(InventoryNotFoundError):
    pass


class TargetLotNotFoundError(InventoryNotFoundError):
    pass


class InventoryConflictError(InventoryError):
    pass


class DuplicateInventoryItemError(InventoryConflictError):
    pass


class InsufficientStockError(InventoryConflictError):
    pass


class ClosedTargetLotError(InventoryConflictError):
    pass


class DuplicateClientEventError(InventoryConflictError):
    pass


__all__ = [
    "ClosedTargetLotError",
    "ConcurrencyConflictError",
    "DuplicateClientEventError",
    "DuplicateInventoryItemError",
    "InsufficientStockError",
    "InvalidInventoryOperationError",
    "InventoryConflictError",
    "InventoryError",
    "InventoryItemNotFoundError",
    "InventoryNotFoundError",
    "TargetLotNotFoundError",
]
