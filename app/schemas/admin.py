from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.domain.enums import AccountStatus, Currency
from app.schemas.payment import Amount


class FundingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: Amount
    currency: Currency


class AccountStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: AccountStatus


class OwnerAssignment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
