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
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class LedgerEntry(Base):
    """Append-only. A database trigger (migration 0002) blocks UPDATE and DELETE."""

    __tablename__ = "ledger_entries"
    __table_args__ = (
        # At most one debit and one credit per payment.
        UniqueConstraint(
            "payment_id", "entry_type", name="uq_ledger_entries_payment_entry_type"
        ),
        CheckConstraint("entry_type IN ('debit', 'credit')", name="entry_type_valid"),
        CheckConstraint("amount > 0", name="amount_positive"),
        Index("ix_ledger_entries_account_history", "account_id", "created_at", "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    payment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payments.id", ondelete="RESTRICT")
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("accounts.id", ondelete="RESTRICT")
    )
    entry_type: Mapped[str] = mapped_column(String(6))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    # clock_timestamp() is taken at insert time, after the account locks are held,
    # so per-account history follows the order in which transfers were applied.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
