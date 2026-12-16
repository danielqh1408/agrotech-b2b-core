from src.shared.kernel.errors import DomainError, InvariantViolationError


class ProductionError(DomainError):
    pass


class ProductionValidationError(ProductionError, InvariantViolationError):
    pass


class InvalidDaneMunicipalityCodeError(ProductionValidationError):
    pass


class InvalidProductionFieldError(ProductionValidationError):
    pass


class UnsupportedVerticalError(ProductionValidationError):
    pass


class DisallowedLivestockEventError(ProductionValidationError):
    pass


class InvalidTransferError(ProductionValidationError):
    pass


class ProductionNotFoundError(ProductionError):
    pass


class FarmNotFoundError(ProductionNotFoundError):
    pass


class ProductionLotNotFoundError(ProductionNotFoundError):
    pass


class ProductionConflictError(ProductionError):
    pass


class DuplicateLotCodeError(ProductionConflictError):
    pass


class ClosedLotMutationError(ProductionConflictError):
    pass


class InsufficientAvailableHeadsError(ProductionConflictError):
    pass


class LotCloseConflictError(ProductionConflictError):
    pass


class ReservationConflictError(ProductionConflictError):
    pass


class DuplicateClientEventError(ProductionConflictError):
    pass
