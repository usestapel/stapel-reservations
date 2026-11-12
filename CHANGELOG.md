# Changelog

All notable changes to stapel-reservations are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Pre-1.0 semver: **minor = breaking**, patch = compatible.

## [Unreleased]

### Added
- `DEFAULT_SCHEDULE.capacity` is a capabilities axis ("Places per slot",
  group `reservations.schedule`), so a requirement such as "twelve people per
  class" resolves to a setting: `{"DEFAULT_SCHEDULE": {"capacity": 12}}`,
  merged over the built-in schedule.

### Changed
- The `listing` resolver named in examples, the E001 hint and the listings
  requirement is `listings.bookables` (stapel-listings 0.29), which also
  answers unpriced listings; the contract is unchanged.

## [0.1.0]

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
