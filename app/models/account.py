import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Uuid,
    func,
    inspect,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.core.exceptions import ImmutableAccountFieldError
from app.db.base import Base
from app.domain.enums import AccountKind, AccountStatus, Currency
from app.domain.money import ZERO

# Also enforced by a database trigger (migration 0005).
IMMUTABLE_FIELDS = (
    "id",
    "owner_user_id",
    "owner_name",
    "created_at",
    "kind",
    "currency",
)


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint(
            "kind = 'system' OR balance >= 0", name="balance_non_negative"
        ),
        CheckConstraint("kind IN ('customer', 'system')", name="kind_valid"),
        CheckConstraint(
            "(kind = 'customer' AND owner_user_id IS NOT NULL) "
            "OR (kind = 'system' AND owner_user_id IS NULL)",
            name="owner_matches_kind",
        ),
        Index("ix_accounts_owner_created", "owner_user_id", "created_at"),
        # One customer account per user, whatever its status.
        Index(
            "uq_accounts_one_customer_per_owner",
            "owner_user_id",
            unique=True,
            postgresql_where=text("kind = 'customer'"),
        ),
        CheckConstraint("currency IN ('INR')", name="currency_supported"),
        CheckConstraint("status IN ('active', 'inactive')", name="status_valid"),
        CheckConstraint(r"owner_name ~ '\S'", name="owner_name_not_blank"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    # NULL only for the system account.
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    kind: Mapped[str] = mapped_column(
        String(10),
        default=AccountKind.CUSTOMER,
        server_default=AccountKind.CUSTOMER.value,
    )
    owner_name: Mapped[str] = mapped_column(String(100))
    balance: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), default=ZERO, server_default=text("0.00")
    )
    currency: Mapped[str] = mapped_column(
        String(3), default=Currency.INR, server_default=Currency.INR.value
    )
    status: Mapped[str] = mapped_column(
        String(20),
        default=AccountStatus.ACTIVE,
        server_default=AccountStatus.ACTIVE.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    @validates(*IMMUTABLE_FIELDS)
    def _keep_identity(self, key: str, value: object) -> object:
        """Reject changes to a saved account. New objects can be set up freely."""
        if not inspect(self).has_identity:
            return value
        unloaded = object()  # an unloaded value cannot be checked, so reject
        current = self.__dict__.get(key, unloaded)
        # A legacy account (before migration 0005) may receive its first owner.
        first_owner = key == "owner_user_id" and current is None
        if current != value and not first_owner:
            raise ImmutableAccountFieldError
        return value
