"""Money rules. Amounts are always Decimal with two places, matching NUMERIC(18,2)."""

import uuid
from decimal import Decimal

# Created by migration 0004. Funding debits it, so the ledger always balances.
SYSTEM_ACCOUNT_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")

ZERO = Decimal("0.00")
# Amounts are stored and returned with two places, e.g. "250" becomes "250.00".
CENT = Decimal("0.01")
MAX_MONEY = Decimal("9999999999999999.99")


def format_money(amount: Decimal) -> str:
    """Canonical text form, so "250" and "250.00" are treated as the same amount."""
    return f"{amount:.2f}"
