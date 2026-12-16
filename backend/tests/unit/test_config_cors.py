import pytest
from pydantic import ValidationError
from pytest import MonkeyPatch
from sqlalchemy.dialects.postgresql import ENUM as PG_ENUM

from src.shared.config import Settings
from src.shared.outbox.models import DeliveryStatus, OutboxDeliveryModel


def test_cors_allowed_origins_json_list(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv(
        "CORS_ALLOWED_ORIGINS",
        '["http://localhost:5173", " https://app.agrotech.co "]',
    )
    settings = Settings(_env_file=None)
    assert settings.cors_allowed_origins == [
        "http://localhost:5173",
        "https://app.agrotech.co",
    ]


def test_cors_allowed_origins_single_origin_string(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "http://localhost:5173")
    settings = Settings(_env_file=None)
    assert settings.cors_allowed_origins == ["http://localhost:5173"]


def test_cors_allowed_origins_comma_separated_with_whitespace(
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "CORS_ALLOWED_ORIGINS",
        " http://localhost:5173 , https://app.agrotech.co , , https://staging.agrotech.co ",
    )
    settings = Settings(_env_file=None)
    assert settings.cors_allowed_origins == [
        "http://localhost:5173",
        "https://app.agrotech.co",
        "https://staging.agrotech.co",
    ]


def test_cors_allowed_origins_empty_or_whitespace_returns_empty_list(
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "")
    assert Settings(_env_file=None).cors_allowed_origins == []

    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "   \t  ")
    assert Settings(_env_file=None).cors_allowed_origins == []


def test_outbox_delivery_status_uses_pg_enum() -> None:
    status_column = OutboxDeliveryModel.__table__.c.status
    assert isinstance(status_column.type, PG_ENUM)
    assert status_column.type.name == "delivery_status_enum"
    assert status_column.type.schema == "shared_outbox"
    assert status_column.type.create_type is False
    assert status_column.type.enums == [DeliveryStatus.PROCESSED.value, DeliveryStatus.FAILED.value]


def test_jwt_secret_key_requires_minimum_32_characters(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET_KEY", "short-secret-key")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_production_rejects_placeholder_jwt_secret(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_SECRET_KEY", "CHANGE_ME_PRODUCTION_PLACEHOLDER_32_CHARS")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_cookie_samesite_none_requires_secure_true(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_COOKIE_SAMESITE", "none")
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "false")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)

    monkeypatch.setenv("AUTH_COOKIE_SECURE", "true")
    settings = Settings(_env_file=None)
    assert settings.auth_cookie_samesite == "none"
    assert settings.auth_cookie_secure is True


def test_cors_rejects_wildcard_origin(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", '["*"]')
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
