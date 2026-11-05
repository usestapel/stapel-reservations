"""i18n error keys of stapel-reservations.

Only ``error.<status>.<slug>`` keys leave this package — human-readable
strings are translations, never literals in responses.
"""
from stapel_core.django.api.errors import register_service_errors

ERR_400_BOOKABLE_TYPE_UNKNOWN = "error.400.bookable_type_unknown"
ERR_400_BOOKABLE_UNKNOWN = "error.400.bookable_unknown"
ERR_400_SCHEDULE_INVALID_TIMEZONE = "error.400.schedule_invalid_timezone"
ERR_400_SCHEDULE_RULES_OVERLAP = "error.400.schedule_rules_overlap"
ERR_400_SCHEDULE_WINDOW_INVALID = "error.400.schedule_window_invalid"
ERR_400_SCHEDULE_EXCEPTION_DUPLICATE = "error.400.schedule_exception_duplicate"
ERR_400_SLOT_RANGE_INVALID = "error.400.slot_range_invalid"
ERR_400_RANGE_EXCEEDS_HORIZON = "error.400.range_exceeds_horizon"
ERR_400_START_IN_PAST = "error.400.start_in_past"
ERR_400_START_NOT_ON_GRID = "error.400.start_not_on_grid"
ERR_403_BOOKING_REQUIRES_ACCOUNT = "error.403.booking_requires_account"
ERR_403_PROVIDER_REQUIRES_ACCOUNT = "error.403.provider_requires_account"
ERR_404_BOOKABLE_NOT_FOUND = "error.404.bookable_not_found"
ERR_404_RESERVATION_NOT_FOUND = "error.404.reservation_not_found"
ERR_409_SLOT_FULL = "error.409.slot_full"
ERR_409_SLOT_NOT_OFFERED = "error.409.slot_not_offered"
ERR_409_BOOKABLE_UNAVAILABLE = "error.409.bookable_unavailable"
ERR_409_RESERVATION_TRANSITION_INVALID = "error.409.reservation_transition_invalid"
ERR_409_CANCELLATION_WINDOW_CLOSED = "error.409.cancellation_window_closed"
ERR_429_TOO_MANY_ACTIVE_RESERVATIONS = "error.429.too_many_active_reservations"
ERR_503_BOOKABLE_UNAVAILABLE = "error.503.bookable_unavailable"

STAPEL_RESERVATIONS_ERRORS = {
    ERR_400_BOOKABLE_TYPE_UNKNOWN: "Unknown bookable type",
    ERR_400_BOOKABLE_UNKNOWN: "This item cannot be booked",
    ERR_400_SCHEDULE_INVALID_TIMEZONE: "Unknown time zone",
    ERR_400_SCHEDULE_RULES_OVERLAP: "Opening hours on one day overlap",
    ERR_400_SCHEDULE_WINDOW_INVALID: "A time window must end after it starts",
    ERR_400_SCHEDULE_EXCEPTION_DUPLICATE: "Each date may have only one exception",
    ERR_400_SLOT_RANGE_INVALID: "The requested period is invalid or longer than {max_days} days",
    ERR_400_RANGE_EXCEEDS_HORIZON: "Bookings open at most {horizon_days} days ahead",
    ERR_400_START_IN_PAST: "This time has already passed",
    ERR_400_START_NOT_ON_GRID: "This time is not one of the offered slots",
    ERR_403_BOOKING_REQUIRES_ACCOUNT: "Sign in to book",
    ERR_403_PROVIDER_REQUIRES_ACCOUNT: "Sign in to manage bookings",
    ERR_404_BOOKABLE_NOT_FOUND: "Not found",
    ERR_404_RESERVATION_NOT_FOUND: "Reservation not found",
    ERR_409_SLOT_FULL: "This slot has just been taken; pick another time",
    ERR_409_SLOT_NOT_OFFERED: "This slot is not open for booking",
    ERR_409_BOOKABLE_UNAVAILABLE: "This item is not available for booking",
    ERR_409_RESERVATION_TRANSITION_INVALID: "The reservation cannot move from {from} to {to}",
    ERR_409_CANCELLATION_WINDOW_CLOSED: "It is too late to cancel this reservation",
    ERR_429_TOO_MANY_ACTIVE_RESERVATIONS: "You have too many active reservations (at most {max})",
    ERR_503_BOOKABLE_UNAVAILABLE: "Booking details are temporarily unavailable; try again shortly",
}

#: Explicit remediation where the status heuristic would mislead.
STAPEL_RESERVATIONS_REMEDIATION = {
    ERR_403_BOOKING_REQUIRES_ACCOUNT: "reauthenticate",
    ERR_403_PROVIDER_REQUIRES_ACCOUNT: "reauthenticate",
    ERR_409_SLOT_FULL: "retry",
    ERR_503_BOOKABLE_UNAVAILABLE: "wait_and_retry",
}

register_service_errors(STAPEL_RESERVATIONS_ERRORS, remediation=STAPEL_RESERVATIONS_REMEDIATION)

__all__ = [
    "STAPEL_RESERVATIONS_ERRORS",
    "ERR_400_BOOKABLE_TYPE_UNKNOWN",
    "ERR_400_BOOKABLE_UNKNOWN",
    "ERR_400_SCHEDULE_INVALID_TIMEZONE",
    "ERR_400_SCHEDULE_RULES_OVERLAP",
    "ERR_400_SCHEDULE_WINDOW_INVALID",
    "ERR_400_SCHEDULE_EXCEPTION_DUPLICATE",
    "ERR_400_SLOT_RANGE_INVALID",
    "ERR_400_RANGE_EXCEEDS_HORIZON",
    "ERR_400_START_IN_PAST",
    "ERR_400_START_NOT_ON_GRID",
    "ERR_403_BOOKING_REQUIRES_ACCOUNT",
    "ERR_403_PROVIDER_REQUIRES_ACCOUNT",
    "ERR_404_BOOKABLE_NOT_FOUND",
    "ERR_404_RESERVATION_NOT_FOUND",
    "ERR_409_SLOT_FULL",
    "ERR_409_SLOT_NOT_OFFERED",
    "ERR_409_BOOKABLE_UNAVAILABLE",
    "ERR_409_RESERVATION_TRANSITION_INVALID",
    "ERR_409_CANCELLATION_WINDOW_CLOSED",
    "ERR_429_TOO_MANY_ACTIVE_RESERVATIONS",
    "ERR_503_BOOKABLE_UNAVAILABLE",
]
