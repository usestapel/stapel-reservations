"""The time model: a schedule's weekly rules and exceptions become slots.

Pure functions over :class:`EffectiveSchedule` — no ORM, no settings — so the
grid is computed the same way for ``GET slots/`` and for the booking check.

- Rules and exceptions are local wall-clock windows in the schedule's IANA
  time zone. Slot starts step through each window by ``slot_step_minutes``
  in wall-clock time; a slot is offered only if ``start + duration`` (wall
  clock) still fits the window.
- DST: a local start that does not exist (the spring-forward gap) is
  skipped; an ambiguous one (the fall-back hour) takes its first occurrence
  (``fold=0``). A slot's end is its start plus the duration in real time.
- Stored and returned instants are UTC.
"""
from __future__ import annotations

import bisect
import datetime as dt
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

UTC = dt.timezone.utc
MINUTES_PER_DAY = 24 * 60


class ScheduleInvalid(ValueError):
    """A rule set the time model refuses; ``key`` is the error slug."""

    def __init__(self, key: str, message: str = ""):
        self.key = key
        super().__init__(message or key)


@dataclass(frozen=True)
class Window:
    """A local wall-clock window, minutes from midnight; ``end`` may be 1440."""

    start: int
    end: int


@dataclass(frozen=True)
class EffectiveSchedule:
    """Everything the grid needs, already validated."""

    timezone: str
    duration_minutes: int
    slot_step_minutes: int
    capacity: int
    lead_time_minutes: int
    horizon_days: int
    cancel_before_minutes: int
    #: weekday (0 = Monday) -> windows, sorted.
    weekly: dict = field(default_factory=dict)
    #: local date -> windows ([] = closed).
    exceptions: dict = field(default_factory=dict)

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


@dataclass(frozen=True)
class Slot:
    start: dt.datetime
    end: dt.datetime


def zone(name: str) -> ZoneInfo:
    """The IANA zone, or :class:`ScheduleInvalid` ``schedule_invalid_timezone``."""
    if not isinstance(name, str) or not name or len(name) > 64:
        raise ScheduleInvalid("schedule_invalid_timezone", f"bad time zone {name!r}")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ScheduleInvalid("schedule_invalid_timezone", f"unknown time zone {name!r}") from None


def parse_hhmm(value: str, *, allow_midnight_end: bool = False) -> int:
    """``"HH:MM"`` -> minutes from midnight; ``"24:00"`` only as an end."""
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
        raise ValueError(f"time must be HH:MM, got {value!r}")
    hours, minutes = value[:2], value[3:]
    if not (hours.isdigit() and minutes.isdigit()):
        raise ValueError(f"time must be HH:MM, got {value!r}")
    h, m = int(hours), int(minutes)
    if allow_midnight_end and h == 24 and m == 0:
        return MINUTES_PER_DAY
    if h > 23 or m > 59:
        raise ValueError(f"time out of range: {value!r}")
    return h * 60 + m


def format_hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def window(start_local: str, end_local: str) -> Window:
    start = parse_hhmm(start_local)
    end = parse_hhmm(end_local, allow_midnight_end=True)
    if end <= start:
        raise ValueError(f"window must end after it starts: {start_local}-{end_local}")
    return Window(start, end)


def sorted_without_overlap(windows) -> tuple[Window, ...]:
    """Sort one day's windows; overlapping ones are ``schedule_rules_overlap``."""
    ordered = sorted(windows, key=lambda w: (w.start, w.end))
    for before, after in zip(ordered, ordered[1:]):
        if after.start < before.end:
            raise ScheduleInvalid(
                "schedule_rules_overlap",
                f"{format_hhmm(before.start)}-{format_hhmm(before.end)} overlaps "
                f"{format_hhmm(after.start)}-{format_hhmm(after.end)}",
            )
    return tuple(ordered)


def weekly_from_rules(rules) -> dict[int, tuple[Window, ...]]:
    """``[{weekday, start_local, end_local}]`` -> weekday -> windows."""
    by_day: dict[int, list[Window]] = {}
    for rule in rules or ():
        weekday = int(rule["weekday"])
        if not 0 <= weekday <= 6:
            raise ValueError(f"weekday must be 0-6, got {weekday}")
        by_day.setdefault(weekday, []).append(window(rule["start_local"], rule["end_local"]))
    return {day: sorted_without_overlap(windows) for day, windows in by_day.items()}


def windows_from_list(windows) -> tuple[Window, ...]:
    """``[{start_local, end_local}]`` -> sorted windows ([] = closed)."""
    return sorted_without_overlap(window(w["start_local"], w["end_local"]) for w in windows or ())


def local_instant(day: dt.date, minutes: int, tz: ZoneInfo) -> dt.datetime | None:
    """The UTC instant of local wall time *minutes* on *day*; ``None`` in a gap.

    An ambiguous wall time resolves to its first occurrence (``fold=0``).
    """
    if minutes >= MINUTES_PER_DAY:
        day = day + dt.timedelta(days=minutes // MINUTES_PER_DAY)
        minutes = minutes % MINUTES_PER_DAY
    naive = dt.datetime.combine(day, dt.time(minutes // 60, minutes % 60))
    aware = naive.replace(tzinfo=tz, fold=0)
    instant = aware.astimezone(UTC)
    if instant.astimezone(tz).replace(tzinfo=None) != naive:
        return None
    return instant


def day_windows(schedule: EffectiveSchedule, day: dt.date, *, with_exceptions: bool = True):
    if with_exceptions and day in schedule.exceptions:
        return schedule.exceptions[day]
    return schedule.weekly.get(day.weekday(), ())


def day_slots(schedule: EffectiveSchedule, day: dt.date, *, with_exceptions: bool = True) -> list[Slot]:
    """The grid of one local date, in start order."""
    tz = schedule.tz
    duration = dt.timedelta(minutes=schedule.duration_minutes)
    step = schedule.slot_step_minutes
    slots = []
    for win in day_windows(schedule, day, with_exceptions=with_exceptions):
        minute = win.start
        while minute + schedule.duration_minutes <= win.end:
            start = local_instant(day, minute, tz)
            if start is not None:
                slots.append(Slot(start, start + duration))
            minute += step
    slots.sort(key=lambda s: s.start)
    return slots


def slots_between(schedule: EffectiveSchedule, start: dt.datetime, end: dt.datetime) -> list[Slot]:
    """Every grid slot whose start lies in ``[start, end)``."""
    tz = schedule.tz
    first = start.astimezone(tz).date() - dt.timedelta(days=1)
    last = end.astimezone(tz).date()
    slots = []
    day = first
    while day <= last:
        slots.extend(s for s in day_slots(schedule, day) if start <= s.start < end)
        day += dt.timedelta(days=1)
    return slots


def slot_at(schedule: EffectiveSchedule, start: dt.datetime, *, with_exceptions: bool = True) -> Slot | None:
    """The grid slot starting exactly at *start*, if there is one."""
    day = start.astimezone(schedule.tz).date()
    for slot in day_slots(schedule, day, with_exceptions=with_exceptions):
        if slot.start == start:
            return slot
    return None


def offered_window(schedule: EffectiveSchedule, now: dt.datetime) -> tuple[dt.datetime, dt.datetime]:
    """``[now + lead time, now + horizon)`` — where a slot start may be booked."""
    return (
        now + dt.timedelta(minutes=schedule.lead_time_minutes),
        now + dt.timedelta(days=schedule.horizon_days),
    )


class Occupancy:
    """Holding reservations of one bookable, sorted, for overlap counts."""

    def __init__(self, intervals):
        self._intervals = sorted(intervals)
        self._starts = [start for start, _ in self._intervals]
        longest = max((end - start for start, end in self._intervals), default=dt.timedelta(0))
        self._longest = longest

    def holders(self, start: dt.datetime, end: dt.datetime) -> int:
        """Reservations whose interval overlaps ``[start, end)``."""
        lo = bisect.bisect_left(self._starts, start - self._longest)
        hi = bisect.bisect_left(self._starts, end)
        return sum(1 for s, e in self._intervals[lo:hi] if s < end and e > start)
