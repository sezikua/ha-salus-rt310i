"""Weekly schedule codec and thermostat-clock helpers for the Salus RT310i.

A day is stored as a 24-character string: six 4-character slots of
[hour][minute][whole degrees][tenths]. Each character encodes ord(c) - 48,
except that the Salus table uses '-' for 47 and "'" for 48. Empty slots are
"0000" and come first; real periods follow in ascending time order.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

MAX_PERIODS = 6
_SPECIAL_VALUE = {"-": 47, "'": 48}
_SPECIAL_CHAR = {v: k for k, v in _SPECIAL_VALUE.items()}


class ScheduleError(ValueError):
    """Raised when a schedule does not follow the thermostat's rules."""


@dataclass(frozen=True, order=True)
class Period:
    """A schedule period: from hour:minute on, hold `temperature` °C."""

    hour: int
    minute: int
    temperature: float

    @property
    def start(self) -> time:
        return time(self.hour, self.minute)

    def as_dict(self) -> dict[str, str | float]:
        return {"time": f"{self.hour:02d}:{self.minute:02d}", "temperature": self.temperature}


def _value(char: str) -> int:
    return _SPECIAL_VALUE.get(char, ord(char) - 48)


def _char(value: int) -> str:
    return _SPECIAL_CHAR.get(value, chr(value + 48))


def decode_day(raw: str) -> list[Period]:
    """Decode one day string into its periods, sorted by start time."""
    text = raw.replace("&lt;", "<").replace("&gt;", ">").strip()
    periods = []
    for i in range(0, len(text) - 3, 4):
        hour, minute, whole, tenths = (_value(c) for c in text[i : i + 4])
        if (hour, minute, whole, tenths) == (0, 0, 0, 0):
            continue
        periods.append(Period(hour, minute, whole + tenths / 10))
    return sorted(periods)


def validate_day(periods: list[Period]) -> list[Period]:
    """Check one day against the rules of the official app; return it sorted."""
    if not 1 <= len(periods) <= MAX_PERIODS:
        raise ScheduleError(f"A day needs 1 to {MAX_PERIODS} periods, got {len(periods)}")
    for period in periods:
        if not 0 <= period.hour <= 23 or period.minute not in (0, 10, 20, 30, 40, 50):
            raise ScheduleError(
                f"Invalid start time {period.hour:02d}:{period.minute:02d}: "
                "hours 0-23, minutes in steps of 10"
            )
        tenths = round(period.temperature * 10)
        if not 50 <= tenths <= 350 or tenths % 5:
            raise ScheduleError(
                f"Invalid temperature {period.temperature}: 5.0-35.0 °C in steps of 0.5"
            )
    ordered = sorted(periods)
    starts = [(p.hour, p.minute) for p in ordered]
    if len(set(starts)) != len(starts):
        raise ScheduleError("Two periods cannot start at the same time")
    return ordered


def encode_day(periods: list[Period]) -> str:
    """Encode 1-6 periods into the 24-character day string."""
    ordered = validate_day(periods)
    slots = [(0, 0, 0, 0)] * (MAX_PERIODS - len(ordered))
    for period in ordered:
        tenths = round(period.temperature * 10)
        slots.append((period.hour, period.minute, tenths // 10, tenths % 10))
    return "".join(_char(h) + _char(m) + _char(t) + _char(f) for h, m, t, f in slots)


def parse_period(item: dict) -> Period:
    """Build a Period from {"time": "HH:MM" | time, "temperature": float}."""
    start = item["time"]
    if isinstance(start, str):
        parts = start.split(":")
        start = time(int(parts[0]), int(parts[1]))
    return Period(start.hour, start.minute, float(item["temperature"]))


def thermostat_now(tz_attr: str | None, dst_disabled_attr: str | None, now: datetime | None = None) -> datetime:
    """Return the thermostat's local wall-clock time as a naive datetime.

    S04 holds the UTC offset in whole hours as a signed byte; when S14 is "0"
    the thermostat applies EU daylight saving time.
    """
    utc_now = (now or datetime.now(UTC)).astimezone(UTC)
    try:
        offset = int(tz_attr or 0)
    except ValueError:
        offset = 0
    if offset > 13:
        offset -= 256
    local = utc_now.replace(tzinfo=None) + timedelta(hours=offset)
    if (dst_disabled_attr or "0") == "0" and _eu_dst_active(utc_now):
        local += timedelta(hours=1)
    return local


def _last_sunday(year: int, month: int) -> date:
    day = date(year, month + 1, 1) - timedelta(days=1) if month < 12 else date(year, 12, 31)
    return day - timedelta(days=(day.weekday() - 6) % 7)


def _eu_dst_active(utc_now: datetime) -> bool:
    year = utc_now.year
    start = datetime.combine(_last_sunday(year, 3), time(1), tzinfo=UTC)
    end = datetime.combine(_last_sunday(year, 10), time(1), tzinfo=UTC)
    return start <= utc_now < end


def period_at(week: list[list[Period]], moment: datetime) -> Period | None:
    """Return the period in force at `moment` (thermostat local time).

    Before the first period of a day, the last period of the previous day
    applies (Sunday precedes Monday).
    """
    if not any(week):
        return None
    day = moment.weekday()
    for offset in range(8):
        periods = week[(day - offset) % 7]
        if not periods:
            continue
        if offset:
            return periods[-1]
        current = [p for p in periods if p.start <= moment.time()]
        if current:
            return current[-1]
    return None


def next_change(week: list[list[Period]], moment: datetime) -> tuple[datetime, Period] | None:
    """Return the next period start after `moment` and that period."""
    for offset in range(8):
        day = moment.date() + timedelta(days=offset)
        for period in week[day.weekday()]:
            start = datetime.combine(day, period.start)
            if start > moment:
                return start, period
    return None
