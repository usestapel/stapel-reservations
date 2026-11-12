## What this is

Schedules, free slots and reservations for a Stapel booking site — over
**opaque bookables**. The module ships knowing nothing about what is booked:
a host registers each bookable type with a comm Function that resolves a
keyed batch of keys to title, price and the provider who owns it. The
contract is `listings.purchasables`, so a service listing is bookable with
no change to listings, and a room, a table or a class from a custom app is
booked through the same calendar.

## Quick start

```python
INSTALLED_APPS = [
    # ...
    "stapel_reservations",
]

STAPEL_RESERVATIONS = {
    "BOOKABLE_TYPES": {
        "listing": {"resolve": "listings.bookables"},  # stapel-booking preset default
    },
}

# urls.py
path("reservations/api/", include("stapel_reservations.urls"))   # -> /reservations/api/v1/...

# settings.py — reminders, completion, idempotency purge (Celery optional)
from stapel_reservations.beat import get_reservations_beat_schedule
CELERY_BEAT_SCHEDULE = {**get_reservations_beat_schedule()}
```

A custom bookable is one resolver and one registration:

```python
from stapel_core.comm import function

@function("hotel.bookables")
def bookables(payload):
    rooms = Room.objects.filter(pk__in=payload["keys"])
    return {str(r.pk): {"title": r.name, "price": str(r.rate), "currency": "USD",
                        "available": r.active, "seller_id": str(r.manager_id),
                        "image": None, "url": f"/rooms/{r.pk}"}
            for r in rooms}

# AppConfig.ready()
from stapel_reservations.registry import register_bookable_type
register_bookable_type("room", {"resolve": "hotel.bookables"})
```

## Concepts

- **Bookable** — an opaque pair `(bookable_type, bookable_key)`. The
  resolver answers "what and whose" (title, price per reservation, the
  provider's `seller_id`); `price: null` books for free. It is asked when a
  reservation is booked and when a provider saves a schedule — never on a
  read.
- **Schedule** — "when": weekly rules in a named IANA time zone, dated
  exceptions (closed, or other hours), duration, step, capacity, lead time,
  horizon, cancellation window. Until the provider saves one, a bookable
  offers `DEFAULT_SCHEDULE` (weekdays 09:00–18:00 UTC, one-hour slots), so a
  fresh site is bookable on day one.
- **Slots** — computed on read from the schedule minus holding
  reservations; never stored. Local wall-clock time; a start inside a DST
  gap is skipped, an ambiguous one takes its first occurrence.
- **Booking** — one idempotent call (`idempotency_key`). The slot is
  re-counted under a lock on the bookable's schedule row: two customers
  racing for the last seat end as one reservation and one
  `error.409.slot_full`. Guests are asked to sign in unless
  `BOOKING_REQUIRES_ACCOUNT` is off.
- **Reservation** — `confirmed` at once (or `pending` with
  `AUTO_CONFIRM` off), cancelled by the customer inside the window or by the
  provider any time, `no_show` after the start, `completed` by the beat an
  hour after the end, `needs_review` when a payment does not match. The
  customer's history and the provider's agenda are anchor-paginated.
- **Payment** — a provider seam: `none` (pay on site) or `mock` (prototype
  posture only). The outcome arrives as `reservations.payment.completed`
  (what providers registered here emit; the mock marks it `simulated`) or
  as the payment module's `payment.completed`, the one path that marks a
  reservation paid. Reservations never emits `payment.completed`.
- **GDPR** — erasure deletes the person's schedules and pseudonymizes them
  on reservations; amounts and times stay.
