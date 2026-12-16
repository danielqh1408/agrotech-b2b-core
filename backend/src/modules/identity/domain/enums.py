from enum import StrEnum


class MemberRole(StrEnum):
    OWNER = "OWNER"
    MANAGER = "MANAGER"
    OPERATOR = "OPERATOR"
