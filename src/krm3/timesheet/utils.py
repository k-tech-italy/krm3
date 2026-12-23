from __future__ import annotations

from decimal import Decimal


def calculate_regular_hours(
    worked_hours: Decimal,
    bank: Decimal,
    due_hours: Decimal,
) -> Decimal:
    """Return regular hours, clamped between zero and the due hours."""
    return min(max(worked_hours - bank, Decimal(0)), due_hours)
