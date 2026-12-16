from src.shared.kernel.errors import ConcurrencyConflictError, DomainError


class FinanceError(DomainError):
    pass


class FinanceValidationError(FinanceError):
    pass


class InvalidFinanceFieldError(FinanceValidationError):
    pass


class ReservedExpenseCategoryError(FinanceValidationError):
    pass


class InvalidMarginSimulationError(FinanceValidationError):
    pass


class FinanceNotFoundError(FinanceError):
    pass


class LotExpenseNotFoundError(FinanceNotFoundError):
    pass


class CapexAssetNotFoundError(FinanceNotFoundError):
    pass


class TargetLotNotFoundError(FinanceNotFoundError):
    pass


class FinanceConflictError(FinanceError):
    pass


class ClosedTargetLotError(FinanceConflictError):
    pass


class DuplicateClientEventError(FinanceConflictError):
    pass


class DuplicateSourceEventError(FinanceConflictError):
    pass


__all__ = [
    "CapexAssetNotFoundError",
    "ClosedTargetLotError",
    "ConcurrencyConflictError",
    "DuplicateClientEventError",
    "DuplicateSourceEventError",
    "FinanceConflictError",
    "FinanceError",
    "FinanceNotFoundError",
    "FinanceValidationError",
    "InvalidFinanceFieldError",
    "InvalidMarginSimulationError",
    "LotExpenseNotFoundError",
    "ReservedExpenseCategoryError",
    "TargetLotNotFoundError",
]
