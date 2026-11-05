"""Serializers for the stapel-reservations API.

The class names are the codegen contract: drf-spectacular names each
component after its serializer minus the ``Serializer`` suffix
(``SlotsResponse``, ``ReservationPage``, …), and the frontend pair generates
its client from those names. Every CharField declares a ``max_length``;
money is a ``DecimalField`` rendered as a string; instants are ISO 8601.
"""
import datetime

from django.core.validators import EmailValidator
from rest_framework import serializers
from stapel_core.django.api.errors import StapelValidationError

from . import fsm, money, slots
from . import models as m
from .errors import ERR_400_SCHEDULE_EXCEPTION_DUPLICATE, ERR_400_SCHEDULE_WINDOW_INVALID

#: Instants leave in UTC whatever the host's TIME_ZONE (the time zone that
#: matters is the schedule's, and it rides alongside).
UTC = datetime.timezone.utc

HHMM = r"^([01][0-9]|2[0-3]):[0-5][0-9]$"
HHMM_END = r"^(([01][0-9]|2[0-3]):[0-5][0-9]|24:00)$"


def _money(**kwargs):
    return serializers.DecimalField(
        max_digits=money.AMOUNT_MAX_DIGITS,
        decimal_places=money.DECIMAL_PLACES,
        coerce_to_string=True,
        **kwargs,
    )


def _check_window(attrs):
    try:
        slots.window(attrs["start_local"], attrs["end_local"])
    except ValueError:
        raise StapelValidationError(ERR_400_SCHEDULE_WINDOW_INVALID) from None
    return attrs


# ── Slots ─────────────────────────────────────────────────────────────────


class SlotSerializer(serializers.Serializer):
    start = serializers.DateTimeField(default_timezone=UTC)
    end = serializers.DateTimeField(default_timezone=UTC)
    capacity = serializers.IntegerField(min_value=m.CAPACITY_MIN, max_value=m.CAPACITY_MAX)
    available = serializers.IntegerField(min_value=0, max_value=m.CAPACITY_MAX)
    bookable = serializers.BooleanField()


class SlotsResponseSerializer(serializers.Serializer):
    bookable_type = serializers.CharField(max_length=m.BOOKABLE_TYPE_MAX_LENGTH)
    bookable_key = serializers.CharField(max_length=m.BOOKABLE_KEY_MAX_LENGTH)
    timezone = serializers.CharField(max_length=m.TIMEZONE_MAX_LENGTH)
    duration_minutes = serializers.IntegerField(min_value=0, max_value=m.DURATION_MAX)
    slots = SlotSerializer(many=True)
    truncated = serializers.BooleanField()


# ── Schedule ──────────────────────────────────────────────────────────────


class WeeklyRuleSerializer(serializers.Serializer):
    weekday = serializers.IntegerField(min_value=0, max_value=6, help_text="0 = Monday … 6 = Sunday.")
    start_local = serializers.RegexField(HHMM, max_length=5, help_text="Local HH:MM.")
    end_local = serializers.RegexField(HHMM_END, max_length=5, help_text="Local HH:MM; 24:00 = midnight.")

    def validate(self, attrs):
        return _check_window(attrs)


class TimeWindowSerializer(serializers.Serializer):
    start_local = serializers.RegexField(HHMM, max_length=5)
    end_local = serializers.RegexField(HHMM_END, max_length=5)

    def validate(self, attrs):
        return _check_window(attrs)


class ScheduleExceptionSerializer(serializers.Serializer):
    date = serializers.DateField(help_text="Local date in the schedule's time zone.")
    windows = TimeWindowSerializer(many=True, max_length=24, help_text="Empty = closed that day.")


class _ScheduleFieldsSerializer(serializers.Serializer):
    timezone = serializers.CharField(max_length=m.TIMEZONE_MAX_LENGTH, help_text="IANA time zone.")
    duration_minutes = serializers.IntegerField(min_value=m.DURATION_MIN, max_value=m.DURATION_MAX)
    slot_step_minutes = serializers.IntegerField(min_value=m.STEP_MIN, max_value=m.STEP_MAX)
    capacity = serializers.IntegerField(min_value=m.CAPACITY_MIN, max_value=m.CAPACITY_MAX)
    lead_time_minutes = serializers.IntegerField(min_value=0, max_value=m.MINUTES_MAX)
    horizon_days = serializers.IntegerField(min_value=1, max_value=m.HORIZON_MAX_DAYS)
    cancel_before_minutes = serializers.IntegerField(min_value=0, max_value=m.MINUTES_MAX)
    rules = WeeklyRuleSerializer(many=True, max_length=m.MAX_RULES)
    exceptions = ScheduleExceptionSerializer(many=True, max_length=m.MAX_EXCEPTIONS)


class ScheduleResponseSerializer(_ScheduleFieldsSerializer):
    exists = serializers.BooleanField(help_text="False while the bookable offers DEFAULT_SCHEDULE.")


class ScheduleUpsertRequestSerializer(_ScheduleFieldsSerializer):
    exceptions = ScheduleExceptionSerializer(many=True, max_length=m.MAX_EXCEPTIONS, required=False, default=list)

    def validate_exceptions(self, value):
        dates = [item["date"] for item in value]
        if len(dates) != len(set(dates)):
            raise StapelValidationError(ERR_400_SCHEDULE_EXCEPTION_DUPLICATE)
        return value


# ── Reservations ──────────────────────────────────────────────────────────


class ContactSnapshotSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=m.CONTACT_NAME_MAX_LENGTH)
    phone = serializers.CharField(max_length=m.CONTACT_PHONE_MAX_LENGTH)
    # A plain CharField checked in validate_email: an email-formatted field
    # with allow_blank emits a oneOf the empty string satisfies twice.
    email = serializers.CharField(
        max_length=m.CONTACT_EMAIL_MAX_LENGTH, required=False, allow_blank=True, default=""
    )

    def validate_email(self, value):
        if value:
            EmailValidator()(value)
        return value


class ReservationCreateRequestSerializer(serializers.Serializer):
    idempotency_key = serializers.UUIDField()
    bookable_type = serializers.CharField(max_length=m.BOOKABLE_TYPE_MAX_LENGTH)
    bookable_key = serializers.CharField(max_length=m.BOOKABLE_KEY_MAX_LENGTH)
    start = serializers.DateTimeField(
        default_timezone=UTC, help_text="An offered slot start (ISO 8601; naive = UTC)."
    )
    contact = ContactSnapshotSerializer()
    comment = serializers.CharField(
        max_length=m.COMMENT_MAX_LENGTH, required=False, allow_blank=True, default=""
    )


class ReservationResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    number = serializers.CharField(max_length=m.RESERVATION_NUMBER_MAX_LENGTH)
    status = serializers.ChoiceField(choices=m.ReservationStatus.choices)
    payment_status = serializers.ChoiceField(choices=m.PaymentStatus.choices)
    bookable_type = serializers.CharField(max_length=m.BOOKABLE_TYPE_MAX_LENGTH)
    bookable_key = serializers.CharField(max_length=m.BOOKABLE_KEY_MAX_LENGTH)
    title = serializers.CharField(max_length=m.TITLE_MAX_LENGTH, allow_blank=True)
    image = serializers.CharField(max_length=m.URL_MAX_LENGTH, allow_null=True)
    start = serializers.DateTimeField(default_timezone=UTC)
    end = serializers.DateTimeField(default_timezone=UTC)
    timezone = serializers.CharField(max_length=m.TIMEZONE_MAX_LENGTH)
    amount = _money(allow_null=True, help_text="Price of the reservation; null = free.")
    currency = serializers.CharField(max_length=m.CURRENCY_MAX_LENGTH, allow_null=True)
    contact = ContactSnapshotSerializer()
    comment = serializers.CharField(max_length=m.COMMENT_MAX_LENGTH, allow_blank=True)
    cancellable = serializers.BooleanField(help_text="The customer may cancel it now.")
    created_at = serializers.DateTimeField(default_timezone=UTC)
    updated_at = serializers.DateTimeField(default_timezone=UTC)


class ReservationPageSerializer(serializers.Serializer):
    """The anchor envelope the two reservation lists return (schema only —
    the views' paginators build the body)."""

    items = ReservationResponseSerializer(many=True)
    next_anchor = serializers.CharField(max_length=64, allow_null=True)
    prev_anchor = serializers.CharField(max_length=64, allow_null=True)
    has_next = serializers.BooleanField()
    has_prev = serializers.BooleanField()
    count = serializers.IntegerField()


class ReservationTransitionRequestSerializer(serializers.Serializer):
    to = serializers.ChoiceField(choices=[(s, s) for s in fsm.PROVIDER_TARGETS])
    reason = serializers.CharField(
        max_length=m.REASON_MAX_LENGTH, required=False, allow_blank=True, default=""
    )
