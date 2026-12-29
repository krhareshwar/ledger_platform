import uuid
from dataclasses import dataclass

from app.domain.enums import UserRole


@dataclass(frozen=True)
class Principal:
    """The authenticated caller. A plain value, so it survives commits and rollbacks."""

    id: uuid.UUID
    role: str
    session_id: uuid.UUID

    @property
    def is_admin(self) -> bool:
        return self.role == UserRole.ADMIN
