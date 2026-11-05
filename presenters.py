"""Presenters for stapel-reservations — the DTO-building layer (§55).

Views never instantiate a ``dto.py`` dataclass (SWAP002) nor import a
concrete presenter (SWAP001); they resolve one through ``get_presenter`` so
a host can swap the presentation via ``STAPEL_SWAP`` without forking.
"""
from __future__ import annotations

from stapel_core.django.swappable import declare_swap, get_presenter

from .dto import (
    ContactDTO,
    ReservationDTO,
    ScheduleDTO,
    ScheduleExceptionDTO,
    SlotDTO,
    SlotsDTO,
    TimeWindowDTO,
    WeeklyRuleDTO,
)

RESERVATION_PRESENTER_KEY = "STAPEL_RESERVATIONS_RESERVATION_PRESENTER"
SCHEDULE_PRESENTER_KEY = "STAPEL_RESERVATIONS_SCHEDULE_PRESENTER"
SLOTS_PRESENTER_KEY = "STAPEL_RESERVATIONS_SLOTS_PRESENTER"
DEFAULT_RESERVATION_PRESENTER = "stapel_reservations.presenters.ReservationPresenter"
DEFAULT_SCHEDULE_PRESENTER = "stapel_reservations.presenters.SchedulePresenter"
DEFAULT_SLOTS_PRESENTER = "stapel_reservations.presenters.SlotsPresenter"

declare_swap(RESERVATION_PRESENTER_KEY, DEFAULT_RESERVATION_PRESENTER)
declare_swap(SCHEDULE_PRESENTER_KEY, DEFAULT_SCHEDULE_PRESENTER)
declare_swap(SLOTS_PRESENTER_KEY, DEFAULT_SLOTS_PRESENTER)


def _or_none(value: str) -> str | None:
    return value or None


class ReservationPresenter:
    """Reservation -> ReservationDTO; ``cancellable`` = the customer may cancel now."""

    def present(self, reservation) -> ReservationDTO:
        from .services.reservations import customer_may_cancel

        return ReservationDTO(
            id=reservation.pk,
            number=reservation.number,
            status=reservation.status,
            payment_status=reservation.payment_status,
            bookable_type=reservation.bookable_type,
            bookable_key=reservation.bookable_key,
            title=reservation.title,
            image=_or_none(reservation.image),
            start=reservation.start,
            end=reservation.end,
            timezone=reservation.timezone,
            amount=reservation.amount,
            currency=_or_none(reservation.currency),
            contact=ContactDTO(
                name=reservation.contact_name,
                phone=reservation.contact_phone,
                email=reservation.contact_email,
            ),
            comment=reservation.comment,
            cancellable=customer_may_cancel(reservation),
            created_at=reservation.created_at,
            updated_at=reservation.updated_at,
        )


class SchedulePresenter:
    """The schedule view dict (``services.schedules.view``) -> ScheduleDTO."""

    def present(self, data: dict) -> ScheduleDTO:
        return ScheduleDTO(
            timezone=data["timezone"],
            duration_minutes=data["duration_minutes"],
            slot_step_minutes=data["slot_step_minutes"],
            capacity=data["capacity"],
            lead_time_minutes=data["lead_time_minutes"],
            horizon_days=data["horizon_days"],
            cancel_before_minutes=data["cancel_before_minutes"],
            rules=[
                WeeklyRuleDTO(weekday=r["weekday"], start_local=r["start_local"], end_local=r["end_local"])
                for r in data["rules"]
            ],
            exceptions=[
                ScheduleExceptionDTO(
                    date=e["date"],
                    windows=[TimeWindowDTO(start_local=w["start_local"], end_local=w["end_local"])
                             for w in e["windows"]],
                )
                for e in data["exceptions"]
            ],
            exists=data["exists"],
        )


class SlotsPresenter:
    """The slot computation (``services.availability.slots_for``) -> SlotsDTO."""

    def present(self, data: dict) -> SlotsDTO:
        return SlotsDTO(
            bookable_type=data["bookable_type"],
            bookable_key=data["bookable_key"],
            timezone=data["timezone"],
            duration_minutes=data["duration_minutes"],
            slots=[SlotDTO(**slot) for slot in data["slots"]],
            truncated=data["truncated"],
        )


def get_reservation_presenter() -> type:
    return get_presenter(RESERVATION_PRESENTER_KEY, default=DEFAULT_RESERVATION_PRESENTER)


def get_schedule_presenter() -> type:
    return get_presenter(SCHEDULE_PRESENTER_KEY, default=DEFAULT_SCHEDULE_PRESENTER)


def get_slots_presenter() -> type:
    return get_presenter(SLOTS_PRESENTER_KEY, default=DEFAULT_SLOTS_PRESENTER)


__all__ = [
    "RESERVATION_PRESENTER_KEY",
    "SCHEDULE_PRESENTER_KEY",
    "SLOTS_PRESENTER_KEY",
    "ReservationPresenter",
    "SchedulePresenter",
    "SlotsPresenter",
    "get_reservation_presenter",
    "get_schedule_presenter",
    "get_slots_presenter",
]
