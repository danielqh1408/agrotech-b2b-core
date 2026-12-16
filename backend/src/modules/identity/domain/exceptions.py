from src.shared.kernel.errors import DomainError, InvariantViolationError


class IdentityError(DomainError):
    pass


class InvalidEmailError(InvariantViolationError):
    pass


class WeakPasswordError(InvariantViolationError):
    pass


class InvalidIdentityFieldError(InvariantViolationError):
    pass


class DuplicateEmailError(IdentityError):
    pass


class DuplicateTaxIdError(IdentityError):
    pass


class InvalidCredentialsError(IdentityError):
    pass


class InvalidTokenError(IdentityError):
    pass


class InactiveAccountError(IdentityError):
    pass


class InsufficientRoleError(IdentityError):
    pass
