from typing import Protocol, runtime_checkable
from uuid import UUID

from src.modules.identity.domain.entities import (
    ActorRecord,
    Organization,
    OrganizationMember,
    TokenClaims,
    TokenPair,
    User,
)
from src.modules.identity.domain.enums import ActorRole, TokenType
from src.modules.identity.domain.value_objects import EmailAddress


@runtime_checkable
class IdentityRepositoryPort(Protocol):
    async def create_organization_with_owner(
        self,
        organization: Organization,
        user: User,
        membership: OrganizationMember,
    ) -> ActorRecord:
        ...

    async def get_actor_by_email(self, email: EmailAddress) -> ActorRecord | None:
        ...

    async def get_actor_by_user_and_org(
        self,
        user_id: UUID,
        organization_id: UUID,
    ) -> ActorRecord | None:
        ...


@runtime_checkable
class PasswordHasherPort(Protocol):
    def hash_password(self, plain_password: str) -> str:
        ...

    def verify_password(self, plain_password: str, password_hash: str) -> bool:
        ...


@runtime_checkable
class TokenProviderPort(Protocol):
    def issue_token_pair(
        self,
        user_id: UUID,
        organization_id: UUID,
        role: ActorRole,
    ) -> TokenPair:
        ...

    def verify_token(self, token: str, expected_type: TokenType) -> TokenClaims:
        ...
