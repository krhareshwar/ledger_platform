from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class IdempotencyKeyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: UUID
    created_at: datetime
    expires_at: datetime
