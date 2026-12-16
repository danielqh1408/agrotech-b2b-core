from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.kernel.events import DomainEvent

OutboxHandler = Callable[[AsyncSession, DomainEvent], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class RegisteredConsumer:
    consumer_name: str
    handler: OutboxHandler


class EventRegistry:
    def __init__(self) -> None:
        self._consumers: dict[str, list[RegisteredConsumer]] = {}

    def register(
        self,
        event_type: str,
        consumer_name: str,
        handler: OutboxHandler,
    ) -> None:
        if not event_type.strip():
            raise ValueError("event_type must not be empty")
        if not consumer_name.strip():
            raise ValueError("consumer_name must not be empty")
        consumers = self._consumers.setdefault(event_type, [])
        if any(existing.consumer_name == consumer_name for existing in consumers):
            raise ValueError(
                f"Duplicate consumer '{consumer_name}' for event_type '{event_type}'"
            )
        consumers.append(RegisteredConsumer(consumer_name=consumer_name, handler=handler))

    def get_consumers(self, event_type: str) -> tuple[RegisteredConsumer, ...]:
        return tuple(self._consumers.get(event_type, ()))

    def registered_event_types(self) -> tuple[str, ...]:
        return tuple(self._consumers.keys())
