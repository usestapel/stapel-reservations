"""Dataclass DTOs — the API models of stapel-reservations (never ORM instances).

Built only by the presenters (``presenters.py``); views never instantiate
them. Money is ``Decimal`` here and a string on the wire; instants are UTC.
"""
from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional


@dataclass
class SlotDTO:
    """One grid slot: its seats and whether it can be booked now."""

    start: datetime.datetime
    end: datetime.datetime
    capacity: int
    available: int
    bookable: bool


@dataclass
class SlotsDTO:
    """Every slot of one bookable in the requested range (complete, unpaginated)."""

    bookable_type: str
    bookable_key: str
    timezone: str
    duration_minutes: int
    slots: list[SlotDTO] = field(default_factory=list)
    truncated: bool = False


@dataclass
class WeeklyRuleDTO:
    """A weekly opening window in local wall-clock time."""

    weekday: int
    start_local: str
    end_local: str


@dataclass
class TimeWindowDTO:
    """A local wall-clock window of one dated exception."""

    start_local: str
    end_local: str


@dataclass
class ScheduleExceptionDTO:
    """A dated override: no windows = closed that day."""

    date: datetime.date
    windows: list[TimeWindowDTO] = field(default_factory=list)


@dataclass
class ScheduleDTO:
    """A bookable's schedule; ``exists`` is false while it offers the default."""

    timezone: str
    duration_minutes: int
    slot_step_minutes: int
    capacity: int
    lead_time_minutes: int
    horizon_days: int
    cancel_before_minutes: int
    rules: list[WeeklyRuleDTO]
    exceptions: list[ScheduleExceptionDTO]
    exists: bool


@dataclass
class ContactDTO:
    """Contact snapshot taken at booking."""

    name: str
    phone: str
    email: str


@dataclass
class ReservationDTO:
    """A reservation as its customer (or provider) sees it."""

    id: int
    number: str
    status: str
    payment_status: str
    bookable_type: str
    bookable_key: str
    title: str
    image: Optional[str]
    start: datetime.datetime
    end: datetime.datetime
    timezone: str
    amount: Optional[Decimal]
    currency: Optional[str]
    contact: ContactDTO
    comment: str
    cancellable: bool
    created_at: datetime.datetime
    updated_at: datetime.datetime
