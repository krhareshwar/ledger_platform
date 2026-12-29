from enum import StrEnum


class UserRole(StrEnum):
    USER = "user"
    ADMIN = "admin"


class AccountKind(StrEnum):
    CUSTOMER = "customer"
    SYSTEM = "system"  # counterparty for admin funding; may go negative


class PaymentKind(StrEnum):
    TRANSFER = "transfer"
    FUNDING = "funding"


class Currency(StrEnum):
    INR = "INR"


class AccountStatus(StrEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"


class PaymentStatus(StrEnum):
    PENDING = "pending"  # exists only inside an uncommitted transfer
    COMPLETED = "completed"


class EntryType(StrEnum):
    DEBIT = "debit"
    CREDIT = "credit"
