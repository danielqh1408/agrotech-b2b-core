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
