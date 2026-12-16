from enum import StrEnum


class ActorRole(StrEnum):
    OWNER = "OWNER"
    MANAGER = "MANAGER"
    OPERATOR = "OPERATOR"


class TokenType(StrEnum):
    ACCESS = "access"
    REFRESH = "refresh"


MemberRole = ActorRole
