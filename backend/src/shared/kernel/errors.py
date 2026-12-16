class DomainError(Exception):
    pass


class InvariantViolationError(DomainError):
    pass


class ConcurrencyConflictError(DomainError):
    pass
