from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import jwt

from src.modules.identity.domain.entities import TokenClaims, TokenPair
from src.modules.identity.domain.enums import ActorRole, TokenType
from src.modules.identity.domain.exceptions import InvalidTokenError

_ALLOWED_ALGORITHMS = frozenset({"HS256", "HS384", "HS512"})
_MIN_SECRET_LENGTH = 32


class JwtTokenProvider:
    def __init__(
        self,
        secret_key: str,
        algorithm: str = "HS256",
        access_token_expire_minutes: int = 15,
        refresh_token_expire_days: int = 7,
    ) -> None:
        stripped_secret = secret_key.strip() if isinstance(secret_key, str) else ""
        if len(stripped_secret) < _MIN_SECRET_LENGTH:
            raise ValueError("secret_key must be at least 32 characters")
        if algorithm not in _ALLOWED_ALGORITHMS:
            raise ValueError(f"Unsupported JWT algorithm: {algorithm}")
        if access_token_expire_minutes <= 0:
            raise ValueError("access_token_expire_minutes must be positive")
        if refresh_token_expire_days <= 0:
            raise ValueError("refresh_token_expire_days must be positive")
        self._secret_key = stripped_secret
        self._algorithm = algorithm
        self._access_ttl = timedelta(minutes=access_token_expire_minutes)
        self._refresh_ttl = timedelta(days=refresh_token_expire_days)

    def issue_token_pair(
        self,
        user_id: UUID,
        organization_id: UUID,
        role: ActorRole,
    ) -> TokenPair:
        now = datetime.now(UTC)
        access_exp = now + self._access_ttl
        refresh_exp = now + self._refresh_ttl

        access_payload = self._build_payload(
            user_id=user_id,
            organization_id=organization_id,
            role=role,
            token_type=TokenType.ACCESS,
            issued_at=now,
            expires_at=access_exp,
        )
        refresh_payload = self._build_payload(
            user_id=user_id,
            organization_id=organization_id,
            role=role,
            token_type=TokenType.REFRESH,
            issued_at=now,
            expires_at=refresh_exp,
        )
        access_token = jwt.encode(access_payload, self._secret_key, algorithm=self._algorithm)
        refresh_token = jwt.encode(refresh_payload, self._secret_key, algorithm=self._algorithm)
        return TokenPair(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in_seconds=int(self._access_ttl.total_seconds()),
        )

    def verify_token(self, token: str, expected_type: TokenType) -> TokenClaims:
        if not isinstance(token, str) or not token.strip():
            raise InvalidTokenError("Invalid or missing token")
        try:
            payload: dict[str, Any] = jwt.decode(
                token,
                self._secret_key,
                algorithms=[self._algorithm],
                options={
                    "require": ["sub", "org_id", "role", "token_type", "iat", "exp", "jti"],
                },
            )
        except jwt.PyJWTError as exc:
            raise InvalidTokenError("Invalid or expired token") from exc

        token_type_raw = payload.get("token_type")
        if token_type_raw != expected_type.value:
            raise InvalidTokenError("Invalid token type")

        try:
            user_id = UUID(str(payload["sub"]))
            organization_id = UUID(str(payload["org_id"]))
            role = ActorRole(str(payload["role"]))
            jti = UUID(str(payload["jti"]))
            issued_at = datetime.fromtimestamp(float(payload["iat"]), tz=UTC)
            expires_at = datetime.fromtimestamp(float(payload["exp"]), tz=UTC)
        except (KeyError, ValueError, TypeError) as exc:
            raise InvalidTokenError("Malformed token claims") from exc

        return TokenClaims(
            user_id=user_id,
            organization_id=organization_id,
            role=role,
            token_type=expected_type,
            issued_at=issued_at,
            expires_at=expires_at,
            jti=jti,
        )

    @staticmethod
    def _build_payload(
        user_id: UUID,
        organization_id: UUID,
        role: ActorRole,
        token_type: TokenType,
        issued_at: datetime,
        expires_at: datetime,
    ) -> dict[str, str | int]:
        return {
            "sub": str(user_id),
            "org_id": str(organization_id),
            "role": role.value,
            "token_type": token_type.value,
            "iat": int(issued_at.timestamp()),
            "exp": int(expires_at.timestamp()),
            "jti": str(uuid4()),
        }
