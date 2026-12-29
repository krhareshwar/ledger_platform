from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

from app.domain.enums import AccountStatus, Currency, EntryType

OwnerName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]


class AccountCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    owner_name: OwnerName
    currency: Currency

    @field_validator("owner_name")
    @classmethod
    def reject_null_character(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("owner_name must not contain null characters")
        return value


class AccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    owner_user_id: UUID | None
    owner_name: str
    balance: Decimal
    currency: Currency
    status: AccountStatus
    created_at: datetime


class TransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    payment_id: UUID
    account_id: UUID
    entry_type: EntryType
    amount: Decimal
    created_at: datetime
