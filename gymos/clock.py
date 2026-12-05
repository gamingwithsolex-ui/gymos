"""Time handling. All business dates are computed in the gym's timezone
(default Asia/Kolkata). Timestamps are stored as UTC ISO-8601 strings."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone, tzinfo

IST = timezone(timedelta(hours=5, minutes=30), "IST")


def get_tz(name: str) -> tzinfo:
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:
        if name == "Asia/Kolkata":  # no DST, so a fixed offset is exact
            return IST
        raise ValueError(f"Unknown timezone: {name}")


def utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc_iso(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


class Clock:
    """Real clock. Tests use FixedClock."""

    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    def now_iso(self) -> str:
        return utc_iso(self.now())

    def local_now(self, tzname: str) -> datetime:
        return self.now().astimezone(get_tz(tzname))

    def today(self, tzname: str) -> date:
        return self.local_now(tzname).date()


class FixedClock(Clock):
    def __init__(self, start: datetime | str):
        if isinstance(start, str):
            start = datetime.fromisoformat(start)
        if start.tzinfo is None:
            start = start.replace(tzinfo=IST)
        self._now = start.astimezone(timezone.utc)

    def now(self) -> datetime:
        return self._now

    def set(self, value: datetime | str) -> None:
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        if value.tzinfo is None:
            value = value.replace(tzinfo=IST)
        self._now = value.astimezone(timezone.utc)

    def advance(self, **kwargs) -> None:
        self._now += timedelta(**kwargs)
