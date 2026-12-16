from dataclasses import dataclass
from uuid import UUID

from src.modules.identity.domain.enums import MemberRole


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
    member_role: MemberRole
