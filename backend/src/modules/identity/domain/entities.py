from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from src.modules.identity.domain.enums import ActorRole, TokenType
from src.modules.identity.domain.exceptions import InvalidIdentityFieldError
from src.modules.identity.domain.value_objects import EmailAddress


def _normalize_required_text(value: str, field_name: str, max_length: int) -> str:
    if not isinstance(value, str):
        raise InvalidIdentityFieldError(f"{field_name} must be a string")
    normalized = value.strip()
    if not normalized or len(normalized) > max_length:
        raise InvalidIdentityFieldError(
            f"{field_name} must be between 1 and {max_length} characters"
        )
    return normalized


@dataclass(frozen=True, slots=True)
class Organization:
    id: UUID
    legal_name: str
    tax_id_nit: str
    created_at: datetime
    is_active: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "legal_name",
            _normalize_required_text(self.legal_name, "legal_name", 200),
        )
        object.__setattr__(
            self,
            "tax_id_nit",
            _normalize_required_text(self.tax_id_nit, "tax_id_nit", 32),
        )


@dataclass(frozen=True, slots=True)
class User:
    id: UUID
    email: EmailAddress
    full_name: str
    password_hash: str
    created_at: datetime
    is_active: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "full_name",
            _normalize_required_text(self.full_name, "full_name", 200),
        )
        if not isinstance(self.password_hash, str) or not self.password_hash.strip():
            raise InvalidIdentityFieldError("password_hash must not be empty")


@dataclass(frozen=True, slots=True)
class OrganizationMember:
    id: UUID
    organization_id: UUID
    user_id: UUID
    role: ActorRole
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ActorRecord:
    user: User
    organization: Organization
    membership: OrganizationMember


@dataclass(frozen=True, slots=True)
class TokenClaims:
    user_id: UUID
    organization_id: UUID
    role: ActorRole
    token_type: TokenType
    issued_at: datetime
    expires_at: datetime
    jti: UUID


@dataclass(frozen=True, slots=True)
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in_seconds: int
    token_type: str = "bearer"
