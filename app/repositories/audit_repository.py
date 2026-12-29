from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import request_id_var
from app.models.audit_log import AuditLog


class AuditRepository:
    """Adds events to the caller's transaction, so they commit together."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def record(
        self,
        event_type: str,
        user_id: UUID | None = None,
        payment_id: UUID | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        self._session.add(
            AuditLog(
                event_type=event_type,
                user_id=user_id,
                payment_id=payment_id,
                request_id=request_id_var.get(),
                details=details,
            )
        )
