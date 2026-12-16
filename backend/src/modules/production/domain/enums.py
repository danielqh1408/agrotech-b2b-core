from enum import StrEnum


class SectorType(StrEnum):
    LIVESTOCK_BOVINE = "LIVESTOCK_BOVINE"
    AQUACULTURE = "AQUACULTURE"
    CROP = "CROP"


class LotType(StrEnum):
    BREEDING = "BREEDING"
    FATTENING = "FATTENING"


class LotStatus(StrEnum):
    ACTIVE = "ACTIVE"
    CLOSED = "CLOSED"


class MarketLockStatus(StrEnum):
    UNLOCKED = "UNLOCKED"
    RESERVED = "RESERVED"
    LOCKED = "LOCKED"


class LivestockEventType(StrEnum):
    PURCHASE = "PURCHASE"
    BIRTH = "BIRTH"
    WEANING = "WEANING"
    INTERNAL_TRANSFER_OUT = "INTERNAL_TRANSFER_OUT"
    INTERNAL_TRANSFER_IN = "INTERNAL_TRANSFER_IN"
    WEIGHING = "WEIGHING"
    DEATH = "DEATH"
    SALE = "SALE"
    CULL_SALE = "CULL_SALE"
