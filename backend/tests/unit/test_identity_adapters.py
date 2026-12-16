from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import uuid4

import jwt
import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.identity.domain.entities import Organization, OrganizationMember, User
from src.modules.identity.domain.enums import ActorRole, TokenType
from src.modules.identity.domain.exceptions import (
    DuplicateEmailError,
    DuplicateTaxIdError,
    InvalidTokenError,
)
from src.modules.identity.domain.ports import (
    IdentityRepositoryPort,
    PasswordHasherPort,
    TokenProviderPort,
)
from src.modules.identity.domain.value_objects import EmailAddress
from src.modules.identity.infrastructure.password_hasher import Argon2PasswordHasher
from src.modules.identity.infrastructure.repository import SqlAlchemyIdentityRepository
from src.modules.identity.infrastructure.token_provider import JwtTokenProvider

_TEST_SECRET = "test-secret-key-with-at-least-32-characters"


def test_argon2_password_hasher_roundtrip() -> None:
    hasher = Argon2PasswordHasher()
    assert isinstance(hasher, PasswordHasherPort)
    digest = hasher.hash_password("SecureAgroPass2026!")
    assert digest.startswith("$argon2id$")
    assert hasher.verify_password("SecureAgroPass2026!", digest) is True
    assert hasher.verify_password("WrongPassword!", digest) is False
    assert hasher.verify_password("SecureAgroPass2026!", "not-a-valid-hash") is False


def test_jwt_token_provider_issue_and_verify() -> None:
    provider = JwtTokenProvider(
        secret_key=_TEST_SECRET,
        algorithm="HS256",
        access_token_expire_minutes=15,
        refresh_token_expire_days=7,
    )
    assert isinstance(provider, TokenProviderPort)

    user_id = uuid4()
    org_id = uuid4()
    pair = provider.issue_token_pair(
        user_id=user_id,
        organization_id=org_id,
        role=ActorRole.OWNER,
    )
    assert pair.token_type == "bearer"
    assert pair.expires_in_seconds == 900

    access_claims = provider.verify_token(pair.access_token, expected_type=TokenType.ACCESS)
    assert access_claims.user_id == user_id
    assert access_claims.organization_id == org_id
    assert access_claims.role == ActorRole.OWNER
    assert access_claims.token_type == TokenType.ACCESS

    refresh_claims = provider.verify_token(pair.refresh_token, expected_type=TokenType.REFRESH)
    assert refresh_claims.user_id == user_id
    assert refresh_claims.organization_id == org_id
    assert refresh_claims.role == ActorRole.OWNER
    assert refresh_claims.token_type == TokenType.REFRESH

    with pytest.raises(InvalidTokenError):
        provider.verify_token(pair.refresh_token, expected_type=TokenType.ACCESS)

    with pytest.raises(InvalidTokenError):
        provider.verify_token(pair.access_token, expected_type=TokenType.REFRESH)


def test_jwt_token_provider_rejects_expired_wrong_secret_malformed_and_missing_claims() -> None:
    provider = JwtTokenProvider(secret_key=_TEST_SECRET)
    other_provider = JwtTokenProvider(secret_key="different-secret-key-with-at-least-32-chars")
    pair = other_provider.issue_token_pair(uuid4(), uuid4(), ActorRole.MANAGER)

    with pytest.raises(InvalidTokenError):
        provider.verify_token(pair.access_token, expected_type=TokenType.ACCESS)

    with pytest.raises(InvalidTokenError):
        provider.verify_token("malformed.jwt.token", expected_type=TokenType.ACCESS)

    expired_token = jwt.encode(
        {
            "sub": str(uuid4()),
            "org_id": str(uuid4()),
            "role": ActorRole.OWNER.value,
            "token_type": TokenType.ACCESS.value,
            "iat": int((datetime.now(UTC) - timedelta(minutes=30)).timestamp()),
            "exp": int((datetime.now(UTC) - timedelta(minutes=5)).timestamp()),
            "jti": str(uuid4()),
        },
        _TEST_SECRET,
        algorithm="HS256",
    )
    with pytest.raises(InvalidTokenError):
        provider.verify_token(expired_token, expected_type=TokenType.ACCESS)

    missing_claims_token = jwt.encode(
        {
            "sub": str(uuid4()),
            "token_type": TokenType.ACCESS.value,
            "iat": int(datetime.now(UTC).timestamp()),
            "exp": int((datetime.now(UTC) + timedelta(minutes=5)).timestamp()),
        },
        _TEST_SECRET,
        algorithm="HS256",
    )
    with pytest.raises(InvalidTokenError):
        provider.verify_token(missing_claims_token, expected_type=TokenType.ACCESS)


def test_jwt_token_provider_rejects_invalid_configuration() -> None:
    with pytest.raises(ValueError):
        JwtTokenProvider(secret_key="too-short")
    with pytest.raises(ValueError):
        JwtTokenProvider(secret_key=_TEST_SECRET, algorithm="none")


class _FakeConstraintOrigError(Exception):
    def __init__(self, constraint_name: str) -> None:
        super().__init__(constraint_name)
        self.constraint_name = constraint_name


class _FakeBeginContext:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, _exc_type: Any, _exc_val: Any, _exc_tb: Any) -> None:
        return None


class _FakeAsyncSession:
    def __init__(self, constraint_name: str) -> None:
        self._constraint_name = constraint_name

    async def __aenter__(self) -> "_FakeAsyncSession":
        return self

    async def __aexit__(self, _exc_type: Any, _exc_val: Any, _exc_tb: Any) -> None:
        return None

    def begin(self) -> _FakeBeginContext:
        return _FakeBeginContext()

    async def scalar(self, _stmt: Any) -> None:
        return None

    def add(self, _obj: Any) -> None:
        return None

    async def flush(self) -> None:
        raise IntegrityError(
            statement="INSERT",
            params={},
            orig=_FakeConstraintOrigError(self._constraint_name),
        )


@pytest.mark.parametrize(
    ("constraint_name", "expected_exception"),
    [
        ("uq_users_email", DuplicateEmailError),
        ("uq_organizations_tax_id_nit", DuplicateTaxIdError),
    ],
)
async def test_repository_translates_integrity_errors_on_race_condition(
    constraint_name: str,
    expected_exception: type[Exception],
) -> None:
    def fake_factory() -> _FakeAsyncSession:
        return _FakeAsyncSession(constraint_name)

    repo = SqlAlchemyIdentityRepository(
        session_factory=cast(async_sessionmaker[AsyncSession], fake_factory),
    )
    assert isinstance(repo, IdentityRepositoryPort)

    now = datetime.now(UTC)
    org = Organization(id=uuid4(), legal_name="Finca Sol", tax_id_nit="900555111-2", created_at=now)
    user = User(
        id=uuid4(),
        email=EmailAddress("sol@finca.co"),
        full_name="Ana Diaz",
        password_hash="$argon2id$hash",
        created_at=now,
    )
    member = OrganizationMember(
        id=uuid4(),
        organization_id=org.id,
        user_id=user.id,
        role=ActorRole.OWNER,
        created_at=now,
    )

    with pytest.raises(expected_exception):
        await repo.create_organization_with_owner(org, user, member)
