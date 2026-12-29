import re
from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    WithJsonSchema,
)

from app.domain.enums import Currency, PaymentKind, PaymentStatus

AMOUNT_PATTERN = re.compile(r"[0-9]{1,16}(\.[0-9]{1,2})?")


def require_decimal_string(value: object) -> object:
    # JSON numbers are parsed as floats and can silently lose precision.
    if not isinstance(value, str) or not AMOUNT_PATTERN.fullmatch(value):
        raise ValueError('amount must be a string such as "250.00"')
    return value


Amount = Annotated[
    Decimal,
    BeforeValidator(require_decimal_string),
    Field(gt=0),
    # By default the docs would also offer a JSON number, which the API rejects.
    WithJsonSchema(
        {
            "type": "string",
            "pattern": f"^{AMOUNT_PATTERN.pattern}$",
            "examples": ["250.00"],
        },
        mode="validation",
    ),
]


class PaymentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_account_id: UUID
    to_account_id: UUID
    amount: Amount
    currency: Currency


class PaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: PaymentKind
    from_account_id: UUID
    to_account_id: UUID
    amount: Decimal
    currency: Currency
    status: PaymentStatus
    created_at: datetime
    completed_at: datetime | None
