import re
from dataclasses import dataclass

from src.modules.identity.domain.exceptions import InvalidEmailError

_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_MAX_EMAIL_LENGTH = 255


@dataclass(frozen=True, slots=True)
class EmailAddress:
    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str):
            raise TypeError("EmailAddress value must be a string")
        normalized = self.value.strip().lower()
        if not normalized or len(normalized) > _MAX_EMAIL_LENGTH:
            raise InvalidEmailError("Invalid email address")
        if not _EMAIL_PATTERN.match(normalized):
            raise InvalidEmailError("Invalid email address")
        object.__setattr__(self, "value", normalized)

    def __str__(self) -> str:
        return self.value
