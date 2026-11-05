# CONFIG.MD — stapel-reservations

Config registry for **stapel-reservations**. One row per configuration key
the module reads, its **source** (`env` = the process environment / the
`STAPEL_RESERVATIONS` settings dict), what it is for, whether it is
required, and its default.

Every key is read through `reservations_settings` (`stapel_reservations.conf`,
namespace `STAPEL_RESERVATIONS`). Resolution order per key:
`settings.STAPEL_RESERVATIONS` dict → a flat Django setting of the same name →
environment variable → the default below. `BOOKING_REQUIRES_ACCOUNT`,
`AUTO_CONFIRM`, `DEFAULT_SCHEDULE_ENABLED` and `PAYMENT` are CTO-facing
config axes.

## stapel-reservations

| Key | Source | Purpose | Required | Default |
|-----|--------|---------|----------|---------|
| BOOKABLE_TYPES | settings | what can be booked: {type_name: {"resolve": "<comm function>"}} merged over the empty built-ins; None removes a type. Empty is system check E001. | yes | {} |
| DEFAULT_SCHEDULE | settings | the schedule an unsaved bookable offers (PUT schedule/ body shape, merged over the built-in default); validated by E005. | no | weekdays 09:00-18:00 UTC, 60 min, capacity 1, lead 60, horizon 60, cancel 1440 |
| DEFAULT_SCHEDULE_ENABLED | env | axis: false = nothing is offered until a provider saves a schedule. | no | true |
| AUTO_CONFIRM | env | axis: false = a new reservation starts pending until the provider confirms. | no | true |
| BOOKING_REQUIRES_ACCOUNT | env | axis: a guest (anonymous account) is refused with `error.403.booking_requires_account`. Not derived from the posture. | no | true |
| MAX_SLOT_RANGE_DAYS | env | longest range GET slots/ answers. | no | 31 |
| MAX_ACTIVE_PER_CUSTOMER | env | holding reservations per customer; over is `error.429.too_many_active_reservations`. | no | 20 |
| REMINDER_MINUTES_BEFORE | env | reminder lead time; 0 disables reminders. | no | 1440 |
| PAYMENT | env | axis: `none` (unpaid) or `mock` (paid at once; prototype stage only, E002/W002), or a registered provider name; a dotted path only from the settings module. | no | none |
| BASE_CURRENCY | env | reporting currency of `Reservation.amount_base`. | no | USD |
| AMOUNT_BASE_CONVERTER | settings | dotted path `(amount, currency, base) -> Decimal or None` computing `amount_base`; default asks `currencies.convert`, NULL when unanswered. | no | stapel_reservations.money.currencies_converter |
| NOTIFY | env | best-effort notifications reservations.booked / .status_changed / .reminder / .new_for_provider. | no | true |
| RESERVATION_URL_TEMPLATE | env | `{reservation_id}` / `{number}` template for notification links; empty = no link. | no | "" |
| ATTEMPT_TTL_DAYS | env | idempotency rows older than this are purged by the beat. | no | 30 |
