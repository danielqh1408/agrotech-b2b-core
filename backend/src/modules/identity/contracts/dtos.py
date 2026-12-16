from dataclasses import dataclass
from uuid import UUID

from src.modules.identity.domain.enums import ActorRole


@dataclass(frozen=True, slots=True)
class TenantActor:
    user_id: UUID
    organization_id: UUID
    role: ActorRole


@dataclass(frozen=True, slots=True)
class OrganizationSummary:
    organization_id: UUID
    legal_name: str
    tax_id_nit: str
    is_active: bool


@dataclass(frozen=True, slots=True)
class MemberContext:
    organization_id: UUID
    user_id: UUID
    member_role: ActorRole
