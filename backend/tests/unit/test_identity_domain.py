from datetime import UTC, datetime
from typing import cast
from uuid import uuid4

import pytest
from sqlalchemy.dialects.postgresql import ENUM as PG_ENUM

from src.modules.identity.domain.entities import Organization, User
from src.modules.identity.domain.enums import ActorRole
from src.modules.identity.domain.exceptions import (
    InvalidEmailError,
    InvalidIdentityFieldError,
)
from src.modules.identity.domain.value_objects import EmailAddress
from src.modules.identity.infrastructure.models import OrganizationMemberModel


def test_email_address_normalizes_and_validates() -> None:
    email = EmailAddress("  Ganadero.Principal@Hacienda.CO  ")
    assert email.value == "ganadero.principal@hacienda.co"
    assert str(email) == "ganadero.principal@hacienda.co"


@pytest.mark.parametrize("raw_email", ["", "   ", "missing-at.co", "@domain.co", "a@b", "a b@c.co"])
def test_email_address_rejects_invalid_values(raw_email: str) -> None:
    with pytest.raises(InvalidEmailError):
        EmailAddress(raw_email)


def test_email_address_rejects_non_string() -> None:
    with pytest.raises(TypeError):
        EmailAddress(cast(str, 12345))


def test_organization_and_user_entity_invariants() -> None:
    now = datetime.now(UTC)
    org = Organization(
        id=uuid4(),
        legal_name="  Hacienda El Roble SAS  ",
        tax_id_nit="  900123456-7 ",
        created_at=now,
    )
    assert org.legal_name == "Hacienda El Roble SAS"
    assert org.tax_id_nit == "900123456-7"

    user = User(
        id=uuid4(),
        email=EmailAddress("owner@roble.co"),
        full_name="  Carlos Mendoza  ",
        password_hash="$argon2id$hashed",
        created_at=now,
    )
    assert user.full_name == "Carlos Mendoza"

    with pytest.raises(InvalidIdentityFieldError):
        Organization(id=uuid4(), legal_name="   ", tax_id_nit="900123", created_at=now)

    with pytest.raises(InvalidIdentityFieldError):
        Organization(id=uuid4(), legal_name="Valid", tax_id_nit="  ", created_at=now)

    with pytest.raises(InvalidIdentityFieldError):
        User(
            id=uuid4(),
            email=EmailAddress("owner@roble.co"),
            full_name="   ",
            password_hash="$argon2id$hashed",
            created_at=now,
        )

    with pytest.raises(InvalidIdentityFieldError):
        User(
            id=uuid4(),
            email=EmailAddress("owner@roble.co"),
            full_name="Carlos",
            password_hash="   ",
            created_at=now,
        )


def test_organization_member_role_uses_pg_enum() -> None:
    role_column = OrganizationMemberModel.__table__.c.member_role
    assert isinstance(role_column.type, PG_ENUM)
    assert role_column.type.name == "member_role_enum"
    assert role_column.type.schema == "identity"
    assert role_column.type.create_type is False
    assert role_column.type.enums == [
        ActorRole.OWNER.value,
        ActorRole.MANAGER.value,
        ActorRole.OPERATOR.value,
    ]
