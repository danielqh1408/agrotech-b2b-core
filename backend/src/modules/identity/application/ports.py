from typing import Protocol
from uuid import UUID

from src.modules.identity.contracts.dtos import OrganizationSummary


class OrganizationRepositoryPort(Protocol):
    async def get_organization(self, organization_id: UUID) -> OrganizationSummary | None:
        ...
