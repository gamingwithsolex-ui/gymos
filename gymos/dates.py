"""Membership date arithmetic.

Convention (documented in docs/ARCHITECTURE.md):
  expiry_date is the LAST DAY the membership is valid (inclusive).
  A 1-month plan starting 2026-01-15 expires 2026-02-14; renewal is due 2026-02-15.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta


def add_months(d: date, months: int) -> date:
    idx = d.year * 12 + (d.month - 1) + months
    year, month = divmod(idx, 12)
    month += 1
    day = min(d.day, calendar.monthrange(year, month)[1])  # clamp 31st -> 28/29/30
    return date(year, month, day)


def compute_expiry(start: date, unit: str, count: int) -> date:
    if count < 1:
        raise ValueError("duration must be at least 1")
    if unit == "month":
        return add_months(start, count) - timedelta(days=1)
    if unit == "day":
        return start + timedelta(days=count - 1)
    raise ValueError(f"unknown duration unit: {unit}")


def renewal_start(old_expiry: date, today: date) -> date:
    """Renewing before/at expiry continues from the next day (no lost days);
    renewing after expiry starts today."""
    if old_expiry >= today:
        return old_expiry + timedelta(days=1)
    return today


def days_left(expiry: date, today: date) -> int:
    return (expiry - today).days


def membership_state(expiry: date, today: date) -> str:
    return "active" if expiry >= today else "expired"


def fmt_display(d: date) -> str:
    """Human format used in WhatsApp messages, e.g. 14 Feb 2026."""
    return f"{d.day} {d.strftime('%b %Y')}"
