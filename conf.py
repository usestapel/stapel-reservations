"""Settings namespace for stapel-reservations.

All configuration is read through ``reservations_settings`` (lazily, at call
time). Resolution order per key: ``settings.STAPEL_RESERVATIONS`` dict -> flat
Django setting of the same name -> environment variable -> default below.

The module is bookable-generic: it ships knowing no bookable types. A host
registers what can be booked in ``BOOKABLE_TYPES`` (merge-over-builtins,
``None`` removes a type); each entry names a comm Function that resolves a
keyed batch of bookable keys to title/price/owner (the
``listings.purchasables`` contract). Reservations never imports a sibling
model. The resolver answers "what and whose"; the module's own ``Schedule``
answers "when".

``PAYMENT`` is a short name from the payment registry (``none``, ``mock``,
plus whatever a deployment registers) or a dotted path to a provider. The
environment may choose among the short names only (``env_enum``).
"""
from stapel_core.conf import AppSettings

#: What a bookable without a saved schedule offers (DEFAULT_SCHEDULE_ENABLED).
#: Weekdays are ISO-like 0 = Monday .. 6 = Sunday.
DEFAULT_SCHEDULE_VALUE = {
    "timezone": "UTC",
    "duration_minutes": 60,
    "slot_step_minutes": 60,
    "capacity": 1,
    "lead_time_minutes": 60,
    "horizon_days": 60,
    "cancel_before_minutes": 1440,
    "rules": [
        {"weekday": day, "start_local": "09:00", "end_local": "18:00"}
        for day in range(5)
    ],
}

#: AppSettings-shaped literal dict: a top-level DEFAULTS lets the
#: capabilities.json emitter introspect axis keys/kinds.
DEFAULTS = {
    # {type_name: {"resolve": "comm.function.name"} | None}, merged over the
    # (empty) built-ins. See registry.py for the resolver contract.
    "BOOKABLE_TYPES": {},
    # The schedule a bookable offers before its provider saves one.
    "DEFAULT_SCHEDULE": DEFAULT_SCHEDULE_VALUE,
    # A fresh booking site is bookable on day one; False = nothing is offered
    # until the provider saves a schedule.
    "DEFAULT_SCHEDULE_ENABLED": True,
    # Axis: True = a new reservation is confirmed at once; False = it waits
    # in "pending" for the provider.
    "AUTO_CONFIRM": True,
    # Axis: may a guest (anonymous account) book? A product decision, so a
    # switch; not derived from the posture.
    "BOOKING_REQUIRES_ACCOUNT": True,
    # GET slots/ answers at most this many days per request.
    "MAX_SLOT_RANGE_DAYS": 31,
    # Holding reservations (pending/confirmed) one customer may have at once.
    "MAX_ACTIVE_PER_CUSTOMER": 20,
    # Reminder this many minutes before the start; 0 disables reminders.
    "REMINDER_MINUTES_BEFORE": 1440,
    # Axis: how a reservation gets paid. "none": it stays unpaid. "mock": a
    # fake reservations.payment.completed (simulated) is emitted in the booking
    # transaction (prototype stage only, check E002/W002).
    "PAYMENT": "none",
    # Reporting currency and the converter
    # ((amount: Decimal, currency: str, base: str) -> Decimal | None).
    "BASE_CURRENCY": "USD",
    "AMOUNT_BASE_CONVERTER": "stapel_reservations.money.currencies_converter",
    # Best-effort notifications (reservations.booked, .status_changed,
    # .reminder to the customer; .new_for_provider to the provider).
    "NOTIFY": True,
    # "{reservation_id}"/"{number}" template for notification links; empty =
    # no link.
    "RESERVATION_URL_TEMPLATE": "",
    # Idempotency rows older than this many days are purged by the beat.
    "ATTEMPT_TTL_DAYS": 30,
}

reservations_settings = AppSettings(
    "STAPEL_RESERVATIONS",
    defaults=DEFAULTS,
    import_strings=("AMOUNT_BASE_CONVERTER",),
    resolvers={"PAYMENT": "stapel_reservations.payment.resolve_payment"},
    env_enum={"PAYMENT": "stapel_reservations.payment.payment_names"},
)

__all__ = ["reservations_settings", "DEFAULTS", "DEFAULT_SCHEDULE_VALUE"]
