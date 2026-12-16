# stapel-reservations — MODULE.md

> Agent-facing map of this module: what it provides, where to extend it
> without forking, and what not to do. Kept in the same change as any edit
> to a seam. See also README.md and CHANGELOG.md.

## What this module provides

- A **Schedule** per opaque bookable `(bookable_type, bookable_key)`: weekly
  rules (local wall clock in an IANA zone), dated exceptions
  (`ScheduleException`), duration, step, capacity, lead time, horizon,
  cancellation window. Until saved, a bookable offers `DEFAULT_SCHEDULE`.
- **Slots computed on read** (`slots.py`, pure; `services/availability.py`).
  Never stored. DST: gap starts skipped, ambiguous starts take `fold=0`.
- **Reservation** with a table FSM (`fsm.py`), idempotent booking
  (`BookingAttempt`), the double-booking guard (`select_for_update()` on the
  `Schedule` row + re-count of overlapping holders), customer history and
  provider agenda (anchor-paginated).
- API under `/reservations/api/v1/` (`bookables/{type}/{key}/slots|schedule/`,
  `reservations/`, `provider/`), facts `reservations.reservation.*`,
  Functions `reservations.*`.
- **Image claim** (since 0.2.0): `Reservation.image` is a `CdnRefField`
  (stapel-core). It snapshots the resolver's image; when that is a CDN ref
  (`<kind>/<64 hex>`) the reservation claims it by construction under the
  frozen key `reservations/reservation/<id>` (a test pins it) for its whole
  life, whatever its status; deleting the row releases it. A URL snapshot is
  not a ref and claims nothing. Without a CDN module installed the claim is a
  no-op. Never write `image` with `QuerySet.update()` / `bulk_update()` (core
  raises `UntrackedCdnRefWrite`); use `stapel_core.django.cdn.claims.update`.

## Extension points (fork-free)

### Settings — `STAPEL_RESERVATIONS` namespace (`conf.py`, registry in CONFIG.MD)

| Key | Default | What it customizes |
|---|---|---|
| `BOOKABLE_TYPES` | `{}` | MERGE registry `{type: {"resolve": "<function>"}}`; `None` removes. Empty = E001. |
| `DEFAULT_SCHEDULE` | weekdays 09–18 UTC, 60-min slots, capacity 1, lead 60, horizon 60 d, cancel 1440 | What an unsaved bookable offers. Validated by E005. |
| `DEFAULT_SCHEDULE_ENABLED` | `True` | Axis. `False` = nothing offered until a schedule is saved. |
| `AUTO_CONFIRM` | `True` | Axis. `False` = new reservations start `pending`. |
| `BOOKING_REQUIRES_ACCOUNT` | `True` | Axis. Guests get `error.403.booking_requires_account`. A switch, not posture. |
| `MAX_SLOT_RANGE_DAYS` | `31` | Longest `GET slots/` range. |
| `MAX_ACTIVE_PER_CUSTOMER` | `20` | Holders per customer; over = 429. |
| `REMINDER_MINUTES_BEFORE` | `1440` | Reminder lead; `0` disables. |
| `PAYMENT` | `"none"` | Axis. Short name (`none`, `mock`, registered) or dotted path; env may set short names only. |
| `BASE_CURRENCY` / `AMOUNT_BASE_CONVERTER` | `"USD"` / `money.currencies_converter` | REPLACE dotted path for `amount_base` (reporting; NULL when unanswered). |
| `NOTIFY` | `True` | Best-effort notifications (4 types). |
| `RESERVATION_URL_TEMPLATE` | `""` | `{reservation_id}`/`{number}` link in notifications. |
| `ATTEMPT_TTL_DAYS` | `30` | Idempotency rows older than this are purged by the beat. |

### The bookable seam (`registry.py`)

```python
from stapel_reservations.registry import register_bookable_type
register_bookable_type("room", {"resolve": "hotel.bookables"})
```

The resolver is a comm Function with the `listings.purchasables` contract
(`schemas/functions/bookables.json`, widened to allow `price: null` = free):
`{"keys": [...]}` → `{key: {title, price, currency, available, max_quantity,
seller_id, image, url}}`. `seller_id` is the provider. Absent key = 400
`bookable_unknown`; `available=false` = 409; unreachable/malformed = 503.
Asked on booking and on schedule save only.

### Payment providers (`payment.py`)

`register_payment_provider(name, factory)`; `start(reservation, emit)` runs
inside the booking transaction (never for a free reservation). `paid` is set
only by the payment consumer (`actions.py`), which reads two facts with one
handler:

- `reservations.payment.completed` — reservations' own fact
  (`schemas/emits/`). A provider registered here emits it, built by
  `payment.payment_completed_payload(reservation, provider_ref=…, simulated=…)`;
  `user_id` is the customer, null for a guest account, `simulated` is true
  when no money moved (the mock). Amount and currency must equal the
  reservation's, otherwise it goes to `needs_review`.
- `payment.completed` — **owned by the payment module (stapel-billing)**,
  only read here, and only when it carries `reference_type == "reservation"`
  (billing ask B1). Reservations never emits it. A host provider that emits
  `payment.completed` for a reservation is deprecated since 0.2.0: next to
  billing that name is validated against billing's schema and refused.

### Serializer seams and presenters (`views.py`, `presenters.py`)

Views inherit `StapelAPIView`. Presentation swaps via `STAPEL_SWAP`
`STAPEL_RESERVATIONS_RESERVATION_PRESENTER` / `_SCHEDULE_PRESENTER` /
`_SLOTS_PRESENTER`.

| View | Guest stance | Request | Response |
|---|---|---|---|
| `SlotsView` (GET) | allowed (AllowAny) | — | `SlotsResponseSerializer` |
| `ScheduleView` (GET / PUT) | GET allowed; PUT: guest 403 `provider_requires_account`, then provider or staff (404 otherwise) | `ScheduleUpsertRequestSerializer` | `ScheduleResponseSerializer` |
| `ReservationListView` (GET / POST) | allowed; POST enforces `BOOKING_REQUIRES_ACCOUNT` | `ReservationCreateRequestSerializer` | `ReservationPage` / `ReservationResponseSerializer` |
| `ReservationDetailView`, `ReservationCancelView` | allowed, `customer_id == me`, no staff bypass | — | `ReservationResponseSerializer` |
| `AgendaView` | denied (guest 403 `provider_requires_account` in the body), `seller_id == me` | — | `ReservationPage` |
| `ProviderTransitionView` | denied (guest 403), seller or staff (404 otherwise) | `ReservationTransitionRequestSerializer` | `ReservationResponseSerializer` |

### Events & functions (comm surface)

| Kind | Name | Payload | Schema |
|---|---|---|---|
| Action (emits) | `reservations.reservation.booked` | `{reservation_id, customer_id, seller_id, bookable_type, bookable_key, start, end, amount, currency, status}` | `schemas/emits/` |
| Action (emits) | `reservations.reservation.status_changed` | `{reservation_id, customer_id, seller_id, from, to, actor, reason?}` | `schemas/emits/` |
| Action (emits) | `reservations.reservation.paid` | `{reservation_id, provider_ref}` | `schemas/emits/` |
| Action (emits) | `reservations.payment.completed` | `{reference_type: "reservation", reference_key, amount, currency, provider_ref, user_id \| null, simulated}` | `schemas/emits/` |
| Action (consumes) | `user.merged` | re-parents customer, seller, schedule owner | `schemas/consumes/` (documentation; never registered) |
| Action (consumes) | `reservations.payment.completed` | own fact (above) | `schemas/emits/` |
| Action (consumes) | `payment.completed` (billing's) | reads `{reference_type: "reservation", reference_key, amount, currency, provider_ref}`, ignores anything else | `schemas/consumes/` (documentation; never registered) |
| Action (consumes) | `user.deleted`, `gdpr.erasure.requested` | via `register_gdpr_owner("reservations", ["account"], …)` | core |
| Function (provides) | `reservations.reservation.status` | `{reservation_id}` → status, payment, ids, times, amount | `schemas/functions/` |
| Function (provides) | `reservations.upcoming_count` | `{user_id}` → `{as_customer, as_provider}` | `schemas/functions/` |
| Function (provides) | `reservations.export` | `{cursor, limit}` → `{rows, cursor, total}` | `schemas/functions/` |
| Function (calls) | `<type resolver>` | bookables contract | `schemas/functions/bookables.json` |
| Signal | `reservations:user:<id>` / `reservations.changed` | `{upcoming_count, as_provider}` | no-op without a transport |
| Notification | `reservations.booked`, `.status_changed`, `.reminder`, `.new_for_provider` | variables in `services/events.variables` | stapel-notifications |

### Beat (`beat.py`)

`get_reservations_beat_schedule()`: reminders (5 min), completion of
confirmed reservations an hour after their end (15 min), idempotency purge
(daily). `manage.py reservations_housekeeping` runs all three.

### Reserved, not built

`RECURRENCE`, `WAITLIST`, `BUFFER_MINUTES`, multi-resource bookings, staff
accounts beyond `seller_id`, calendar sync (ask K1).

## Upgrading to 0.2.0 (image claim)

0.1.x never claimed the image, so a CDN ref a reservation held was unknown to
the CDN: once the bookable let go of it, the sweep could reap it and the
reservation's picture dangled. Migration `0002` re-types the column and runs no
DDL (`sqlmigrate` is `-- (no-op)` on PostgreSQL; `max_length=500` already holds
a ref). On a host that runs the CDN:

1. Pause the CDN sweep (`sweep_unclaimed` task / beat entry).
2. Deploy 0.2.0 (`stapel-core>=0.105.0`, `stapel-cdn>=0.33.0`) and migrate.
3. `python manage.py cdn_claims_sync --json` re-asserts every claim from the
   rows (additive, idempotent).
4. Run it a second time: it must report `added: 0`.
5. Verify: `python manage.py cdn_sweep_unclaimed --dry-run --as-of +49h --json`
   lists none of the refs your reservations hold.
6. Restore the sweep.

## Tests

`tests/test_cdn_claims.py` runs the real CDN sweep a TTL plus an hour ahead
(`stapel_cdn.testing.sweep_survival`) over a booking, status moves, GDPR
erasure, the user merge, delete and a replaced image, and pins the claim key.
The suite installs `stapel_cdn` (test extra, passthrough storage) and
`pyproject.toml` sets `cdn_claim_proof = "require"`: a whole run with an
unproven claim model is red. The contract emission stays {reservations + core}.

## Contract emission

`make contract` emits `docs/{schema,flows,errors,capabilities}.json`,
`docs/llms.txt` and README.md (from `docs/readme.md`); enum names pinned in
`_codegen_settings.enum_name_overrides()`. Instants on the wire are UTC
regardless of the host's `TIME_ZONE`.

## Anti-patterns

- **Never import a sibling module** (`stapel_listings`, `stapel_calendar`,
  `stapel_billing`, …); `tests/test_architecture.py` greps the package.
- **Never call the resolver on a read path** (slots, schedule, lists).
- **Never count holders outside the schedule-row lock** when writing.
- **Never store slots.**
- **Never write `Reservation.image` with `QuerySet.update()` / `bulk_update()`**;
  the claim sees only `save()`, delete and `bulk_create` (use
  `stapel_core.django.cdn.claims.update`).
- **Never emit a fact another module owns, and never pass `schema=` to
  `on_action` for one**: the owner's `schemas/emits/` file is the contract
  (`tests/test_fact_schemas.py`, `tests/test_billing_seam.py`).
- **Never set `status`/`payment_status` directly**; go through
  `services.reservations.transition` / the payment consumer.
