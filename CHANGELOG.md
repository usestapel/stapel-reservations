# Changelog

All notable changes to stapel-reservations are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Pre-1.0 semver: **minor = breaking**, patch = compatible.

## [0.2.0] - 2026-12-16

The reservation's picture is claimed. **Breaking for deployments** (floors,
backfill); the API is unchanged (`docs/schema.json` has no diff).

- **Fix: a booked reservation's picture dangled when the bookable let go.**
  `Reservation.image` snapshots the resolver's image; when that is a CDN ref
  (`<kind>/<64 hex>`) nothing told the CDN the reservation held it, so its
  collector could reap the media once the source released it. It is now a
  `CdnRefField` (stapel-core 0.105) and `Reservation.cdn_claim` claims the ref
  by construction under the frozen key `reservations/reservation/<id>`. The
  reservation holds it for its whole life, whatever its status (cancelled and
  completed reservations keep their picture); deleting the row releases it. A
  URL snapshot is not a ref and claims nothing. No write path used
  `QuerySet.update` on `image`; a bare update is now refused
  (`UntrackedCdnRefWrite`).
- **Migration `0002_cdn_ref_fields`**: one `AlterField`, no DDL (`sqlmigrate`
  prints `-- (no-op)` on PostgreSQL 16; `max_length=500` already holds a ref,
  so no column is widened).
- **Floors**: `stapel-core>=0.105.0,<1.0`; test extra `stapel-cdn>=0.33.0,<1.0`;
  `cdn_claim_proof = "require"` in the pytest config.
- **Tests**: `tests/test_cdn_claims.py` proves survival at TTL + 1 h after a
  booking, through status moves, GDPR erasure and the user merge, release on
  delete and on a replaced image, the pinned key and the refused bare update.
- `docs/errors.json` regenerated under stapel-core 0.105.0 (core's
  `error.403.delegation_scope`).
- **Upgrade (hosts running the CDN)**: pause the CDN sweep, deploy, run
  `manage.py cdn_claims_sync --json`, run it again and check `added: 0`, verify
  `manage.py cdn_sweep_unclaimed --dry-run --as-of +49h --json` lists none of
  the refs your reservations hold, restore the sweep. Details in MODULE.md.

## [0.1.0] - 2026-11-28

- **Contract profile 2:** `docs/schema.v2.json` beside `docs/schema.json`, for
  a native client generator; `tests/test_contract_profile2.py` on stapel-tools
  0.84.0 `contract_gates`; `make contract-check` in CI. Requires
  stapel-core 0.99.3 (errors.json and the generic 404 binding).

### Added
- `DEFAULT_SCHEDULE.capacity` is a capabilities axis ("Places per slot",
  group `reservations.schedule`), so a requirement such as "twelve people per
  class" resolves to a setting: `{"DEFAULT_SCHEDULE": {"capacity": 12}}`,
  merged over the built-in schedule.
- Fact **`reservations.payment.completed`** `{reference_type: "reservation",
  reference_key, amount, currency, provider_ref, user_id | null, simulated}`
  (`schemas/emits/`): what the `PAYMENT` providers registered in reservations
  emit; the payment consumer reads it and billing's `payment.completed` alike.
  `payment.payment_completed_payload()` builds it.

### Changed
- The `listing` resolver named in examples, the E001 hint and the listings
  requirement is `listings.bookables` (stapel-listings 0.29), which also
  answers unpriced listings; the contract is unchanged.

### Fixed
- **`PAYMENT="mock"` next to stapel-billing refused every priced booking**
  (`payment.completed violates schema: 'user_id' is a required property`).
  `payment.completed` is billing's fact with billing's shape; the mock
  emitted it with reservations' shape. The mock now emits
  `reservations.payment.completed` (`simulated: true`, `user_id` null for a
  guest) and reservations never emits `payment.completed`.
- **Reservations' consumer schemas replaced their owners' emit schemas.**
  `on_action(..., schema=)` for `payment.completed` and `user.merged` wrote
  reservations' copy into the one per-name registry the emitter is
  validated against (stapel-core < 0.96); with core's autoload running
  first, billing's own `payment.completed` was refused (`'reference_type' is
  a required property`) and stapel-auth's `user.merged` was checked against
  reservations' looser copy. Consumers now subscribe without a schema and
  read tolerantly; `tests/test_fact_schemas.py` fails when a consumed
  fact's schema reaches the registry or when reservations emits a fact it
  does not declare or that does not match its file;
  `tests/test_billing_seam.py` walks the mock under the released billing's
  schema.

### Deprecated
- A host `PAYMENT` provider emitting `payment.completed` for a reservation:
  emit `reservations.payment.completed`
  (`stapel_reservations.payment.payment_completed_payload`). The consumer
  still reads `payment.completed` with `reference_type == "reservation"`
  (billing ask B1), but next to billing that name carries billing's schema
  and such an emit is refused.

First release: schedules, slots and reservations over opaque bookables
(spec slices S1 and S2 in one release).

### Added
- **Bookable registry** (`BOOKABLE_TYPES`, merge-over-builtins, empty by
  default; `register_bookable_type()`), and the keyed-batch resolver
  contract `schemas/functions/bookables.json` — the `listings.purchasables`
  contract, with `price: null` booking for free — validated on every reply.
  An unreachable or malformed resolver answers 503, never a guess.
- **Schedules**: weekly rules in an IANA time zone, dated exceptions,
  duration/step/capacity/lead time/horizon/cancellation window;
  `GET/PUT bookables/{type}/{key}/schedule/` (provider or staff; strangers
  404); `DEFAULT_SCHEDULE` until saved (`exists: false`, never 404).
- **Slots** computed on read (`GET …/slots/?start=&end=`, ≤ 31 days, complete
  for the range), DST-correct (gap skipped, ambiguous = first occurrence),
  zero comm calls.
- **Booking** (`POST reservations/`): idempotent on `idempotency_key`
  (replay = 200), grid / lead time / horizon / exception checks, the
  double-booking guard (`select_for_update()` on the schedule row, holders
  re-counted under it), `BOOKING_REQUIRES_ACCOUNT`, `MAX_ACTIVE_PER_CUSTOMER`.
- **Lifecycle**: FSM table (`fsm.TRANSITIONS`), `AUTO_CONFIRM`, customer
  cancel inside the window, provider confirm / cancel / no-show (after the
  start) with a staff bypass, completion by beat, anchor-paginated customer
  history and provider agenda.
- **Events** `reservations.reservation.booked|status_changed|paid` inside
  `mutate_and_emit`; `reservations.changed` realtime signal; four
  notification types.
- **Payment seam** `PAYMENT` = `none` | `mock` | registered provider; the
  `payment.completed` consumer is the only path to `paid`, a mismatch sends
  the reservation to `needs_review`.
- **Functions** `reservations.reservation.status`,
  `reservations.upcoming_count`, `reservations.export`.
- **`user.merged`** re-parents both roles and schedules; **GDPR owner**
  `reservations` (`account`): schedules deleted, reservations pseudonymized,
  amounts kept.
- **Checks** E001, E003, W001, E002/W002, E004, E005 (default schedule).
- Admin, beat (`get_reservations_beat_schedule`), `reservations_housekeeping`
  command, contract triad, capabilities, llms.txt, README.
