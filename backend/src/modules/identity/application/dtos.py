from dataclasses import dataclass
from uuid import UUID

from src.modules.identity.contracts.dtos import TenantActor
from src.modules.identity.domain.entities import TokenPair
from src.modules.identity.domain.enums import ActorRole


@dataclass(frozen=True, slots=True)
class RegisterOrganizationCommand:
    legal_name: str
    tax_id_nit: str
    full_name: str
    email: str
    password: str


@dataclass(frozen=True, slots=True)
class AuthenticateUserCommand:
    email: str
    password: str


@dataclass(frozen=True, slots=True)
class AuthSessionResult:
    actor: TenantActor
    email: str
    full_name: str
    organization_legal_name: str
    organization_tax_id_nit: str
    tokens: TokenPair


@dataclass(frozen=True, slots=True)
class CurrentActorProfile:
    user_id: UUID
    organization_id: UUID
    role: ActorRole
    email: str
    full_name: str
    organization_legal_name: str
    organization_tax_id_nit: str
    is_active: bool
