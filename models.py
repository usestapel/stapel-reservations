"""Models of stapel-reservations.

A bookable is an opaque pair ``(bookable_type, bookable_key)``; nothing here
has a foreign key into a sibling module. Users are referenced by id strings
(``str(user.pk)``), not foreign keys: an erased reservation keeps its
economics under a pseudonymized id, which a foreign key cannot hold.

Times are stored in UTC. A schedule's rules are local wall-clock times in
its IANA ``timezone``; slots are computed on read (``slots.py``), never
stored.
"""
from __future__ import annotations

from django.db import models
from stapel_core.access import access
from stapel_core.django.cdn import CdnClaim, CdnRefField

from . import money

USER_ID_MAX_LENGTH = 64
BOOKABLE_TYPE_MAX_LENGTH = 32
BOOKABLE_KEY_MAX_LENGTH = 255
TITLE_MAX_LENGTH = 255
URL_MAX_LENGTH = 500
CURRENCY_MAX_LENGTH = 3
TIMEZONE_MAX_LENGTH = 64
RESERVATION_NUMBER_MAX_LENGTH = 16
CONTACT_NAME_MAX_LENGTH = 120
CONTACT_PHONE_MAX_LENGTH = 32
CONTACT_EMAIL_MAX_LENGTH = 254
COMMENT_MAX_LENGTH = 500
REASON_MAX_LENGTH = 200
PROVIDER_REF_MAX_LENGTH = 128

#: Validation bounds of a schedule (spec A.3).
MAX_RULES = 42
MAX_EXCEPTIONS = 366
DURATION_MIN, DURATION_MAX = 5, 1440
STEP_MIN, STEP_MAX = 5, 1440
CAPACITY_MIN, CAPACITY_MAX = 1, 1000
HORIZON_MAX_DAYS = 365
MINUTES_MAX = 60 * 24 * 365


def _amount_field(**kwargs):
    return models.DecimalField(
        max_digits=money.AMOUNT_MAX_DIGITS,
        decimal_places=money.DECIMAL_PLACES,
        **kwargs,
    )


class ReservationStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    CONFIRMED = "confirmed", "Confirmed"
    COMPLETED = "completed", "Completed"
    CANCELLED_BY_CUSTOMER = "cancelled_by_customer", "Cancelled by customer"
    CANCELLED_BY_PROVIDER = "cancelled_by_provider", "Cancelled by provider"
    NO_SHOW = "no_show", "No-show"
    NEEDS_REVIEW = "needs_review", "Needs review"


class PaymentStatus(models.TextChoices):
    UNPAID = "unpaid", "Unpaid"
    PENDING = "pending", "Pending"
    PAID = "paid", "Paid"
    REFUNDED = "refunded", "Refunded"


#: The statuses that occupy capacity.
HOLDING_STATUSES = (ReservationStatus.PENDING, ReservationStatus.CONFIRMED)


@access.ops
class Schedule(models.Model):
    """When one bookable can be booked.

    ``explicit=False`` marks a row that exists only as the lock anchor of a
    bookable that still offers ``DEFAULT_SCHEDULE``: its own fields are
    ignored and the default is read from settings on every request.
    """

    bookable_type = models.CharField(
        max_length=BOOKABLE_TYPE_MAX_LENGTH,
        help_text="Registered bookable type (BOOKABLE_TYPES key).",
    )
    bookable_key = models.CharField(
        max_length=BOOKABLE_KEY_MAX_LENGTH,
        help_text="Opaque key the type resolver understands.",
    )
    owner_id = models.CharField(
        max_length=USER_ID_MAX_LENGTH, blank=True, default="", db_index=True,
        help_text="seller_id of the bookable when the schedule was saved.",
    )
    explicit = models.BooleanField(
        default=True,
        help_text="False: a lock anchor that offers DEFAULT_SCHEDULE.",
    )
    timezone = models.CharField(
        max_length=TIMEZONE_MAX_LENGTH, default="UTC",
        help_text="IANA time zone the rules are written in.",
    )
    duration_minutes = models.PositiveIntegerField(default=60, help_text="Length of one reservation.")
    slot_step_minutes = models.PositiveIntegerField(default=60, help_text="Distance between slot starts.")
    capacity = models.PositiveIntegerField(default=1, help_text="Reservations one slot holds.")
    lead_time_minutes = models.PositiveIntegerField(default=60, help_text="Slots starting sooner are not offered.")
    horizon_days = models.PositiveIntegerField(default=60, help_text="Nothing further ahead is offered.")
    cancel_before_minutes = models.PositiveIntegerField(
        default=1440, help_text="The customer may cancel until this long before the start.",
    )
    rules = models.JSONField(
        default=list, blank=True,
        help_text="Weekly rules [{weekday 0-6, start_local HH:MM, end_local HH:MM}].",
    )
    created_at = models.DateTimeField(auto_now_add=True, help_text="When the row was first written.")
    updated_at = models.DateTimeField(auto_now=True, help_text="Last save.")

    class Meta:
        app_label = "reservations"
        constraints = [
            models.UniqueConstraint(
                fields=["bookable_type", "bookable_key"],
                name="reservations_schedule_one_per_bookable",
            ),
        ]

    def __str__(self) -> str:
        return f"Schedule({self.bookable_type}:{self.bookable_key})"


@access.ops
class ScheduleException(models.Model):
    """One dated override: ``windows=[]`` closes the day, otherwise replaces it."""

    schedule = models.ForeignKey(
        Schedule, on_delete=models.CASCADE, related_name="exceptions",
        help_text="The schedule this date belongs to.",
    )
    date = models.DateField(help_text="Local date in the schedule's time zone.")
    windows = models.JSONField(
        default=list, blank=True,
        help_text="[] closes the day; [{start_local, end_local}] replaces its rules.",
    )

    class Meta:
        app_label = "reservations"
        ordering = ["date"]
        constraints = [
            models.UniqueConstraint(
                fields=["schedule", "date"],
                name="reservations_exception_one_per_date",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.schedule_id}@{self.date}"


@access.standard
class Reservation(models.Model):
    number = models.CharField(
        max_length=RESERVATION_NUMBER_MAX_LENGTH, unique=True,
        help_text="Human reservation number YYYYMMDD-XXXXXX; never the pk.",
    )
    customer_id = models.CharField(
        max_length=USER_ID_MAX_LENGTH,
        help_text="str(user.pk) of the customer; a pseudonym after erasure.",
    )
    seller_id = models.CharField(
        max_length=USER_ID_MAX_LENGTH, blank=True, default="",
        help_text="Provider (the bookable's seller_id) at booking time.",
    )
    schedule = models.ForeignKey(
        Schedule, on_delete=models.SET_NULL, null=True, blank=True, related_name="reservations",
        help_text="The schedule the slot came from; NULL once it is erased.",
    )
    bookable_type = models.CharField(
        max_length=BOOKABLE_TYPE_MAX_LENGTH,
        help_text="Bookable type at booking time.",
    )
    bookable_key = models.CharField(
        max_length=BOOKABLE_KEY_MAX_LENGTH,
        help_text="Bookable key at booking time.",
    )
    title = models.CharField(
        max_length=TITLE_MAX_LENGTH, blank=True, default="",
        help_text="Snapshot of the resolver title.",
    )
    image = CdnRefField(
        max_length=URL_MAX_LENGTH, blank=True, default="",
        help_text="Snapshot image reference, empty when none.",
    )
    start = models.DateTimeField(help_text="Slot start (UTC).")
    end = models.DateTimeField(help_text="Slot end (UTC).")
    timezone = models.CharField(
        max_length=TIMEZONE_MAX_LENGTH, default="UTC",
        help_text="The schedule's time zone at booking time.",
    )
    status = models.CharField(
        max_length=24, choices=ReservationStatus.choices,
        default=ReservationStatus.CONFIRMED, db_index=True,
        help_text="Lifecycle status; moved only through the FSM (fsm.py).",
    )
    payment_status = models.CharField(
        max_length=16, choices=PaymentStatus.choices, default=PaymentStatus.UNPAID,
        help_text="Payment axis; set by the payment.completed consumer.",
    )
    amount = _amount_field(null=True, blank=True)
    currency = models.CharField(
        max_length=CURRENCY_MAX_LENGTH, blank=True, default="",
        help_text="ISO 4217 code of amount; empty for a free reservation.",
    )
    amount_base = _amount_field(null=True, blank=True)
    base_currency = models.CharField(
        max_length=CURRENCY_MAX_LENGTH, blank=True, default="",
        help_text="BASE_CURRENCY amount_base is expressed in.",
    )
    contact_name = models.CharField(max_length=CONTACT_NAME_MAX_LENGTH, help_text="Contact snapshot: name.")
    contact_phone = models.CharField(max_length=CONTACT_PHONE_MAX_LENGTH, help_text="Contact snapshot: phone.")
    contact_email = models.CharField(
        max_length=CONTACT_EMAIL_MAX_LENGTH, blank=True, default="",
        help_text="Contact snapshot: e-mail, optional.",
    )
    comment = models.CharField(
        max_length=COMMENT_MAX_LENGTH, blank=True, default="",
        help_text="Customer comment at booking.",
    )
    cancel_reason = models.CharField(
        max_length=REASON_MAX_LENGTH, blank=True, default="",
        help_text="Reason the provider gave when cancelling.",
    )
    provider_ref = models.CharField(
        max_length=PROVIDER_REF_MAX_LENGTH, blank=True, default="",
        help_text="Payment provider reference from payment.completed.",
    )
    reminder_sent_at = models.DateTimeField(
        null=True, blank=True,
        help_text="When the reminder left; NULL = not yet (the dedup key).",
    )
    created_at = models.DateTimeField(auto_now_add=True, help_text="When the reservation was booked.")
    updated_at = models.DateTimeField(auto_now=True, help_text="Last status or payment change.")

    # Claim key `reservations/reservation/<id>` is frozen (a test pins it). A
    # reservation keeps what it shows: it claims its snapshot image for its whole
    # life, cancelled or not; a URL snapshot is not a ref and claims nothing.
    cdn_claim = CdnClaim(
        service="reservations", entity_type="reservation",
        proof="tests/test_cdn_claims.py::test_reservation_image_survives_sweep",
    )

    class Meta:
        app_label = "reservations"
        ordering = ["-id"]
        indexes = [
            models.Index(fields=["bookable_type", "bookable_key", "start"],
                         name="reservations_bookable_start"),
            models.Index(fields=["customer_id", "-id"], name="reservations_customer_desc"),
            models.Index(fields=["seller_id", "start", "id"], name="reservations_seller_start"),
        ]

    def __str__(self) -> str:
        return f"Reservation {self.number} ({self.status})"


@access.ops
class BookingAttempt(models.Model):
    """Idempotency row: one reservation per (customer, client idempotency key)."""

    customer_id = models.CharField(
        max_length=USER_ID_MAX_LENGTH,
        help_text="str(user.pk) that submitted the key.",
    )
    idempotency_key = models.UUIDField(help_text="Client key; a replay returns the same reservation.")
    reservation = models.ForeignKey(
        Reservation, on_delete=models.CASCADE, related_name="attempts",
        help_text="The reservation this key produced.",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True, help_text="When the key was first used.")

    class Meta:
        app_label = "reservations"
        constraints = [
            models.UniqueConstraint(
                fields=["customer_id", "idempotency_key"],
                name="reservations_one_per_key",
            ),
        ]
