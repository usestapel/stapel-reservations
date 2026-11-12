"""stapel-reservations capabilities.json emitter — thin shim over stapel_tools.capabilities."""
from pathlib import Path

from stapel_tools.capabilities import axis_group_rules, run_capabilities_cli

CAPACITY_AXIS = "DEFAULT_SCHEDULE.capacity"


def main(argv=None):
    from stapel_reservations._codegen import _configure

    _configure()
    from stapel_reservations.conf import DEFAULTS
    from stapel_reservations.urls import GATE_REGISTRY

    # Five CTO-facing axes, all behavioural (no endpoint is unmounted):
    # BOOKING_REQUIRES_ACCOUNT (guest booking), AUTO_CONFIRM (manual
    # confirmation), DEFAULT_SCHEDULE_ENABLED (bookable on day one), PAYMENT
    # (none | mock | a registered provider) and DEFAULT_SCHEDULE.capacity
    # (seats per slot). The dotted key names one field of the DEFAULT_SCHEDULE
    # dict; a host sets it as {"DEFAULT_SCHEDULE": {"capacity": n}}, which is
    # merged over the built-in schedule. BOOKABLE_TYPES is the extension seam.
    axes = {
        "BOOKING_REQUIRES_ACCOUNT", "AUTO_CONFIRM", "DEFAULT_SCHEDULE_ENABLED", "PAYMENT",
        CAPACITY_AXIS,
    }
    defaults = {**DEFAULTS, CAPACITY_AXIS: DEFAULTS["DEFAULT_SCHEDULE"]["capacity"]}
    return run_capabilities_cli(
        argv,
        repo=Path(__file__).resolve().parent,
        canonical_prefix="/reservations/api/v1",
        defaults=defaults,
        registry=GATE_REGISTRY,
        is_axis=lambda k: k in axes,
        axis_group=axis_group_rules(
            exact={
                "BOOKING_REQUIRES_ACCOUNT": "reservations.booking",
                "AUTO_CONFIRM": "reservations.booking",
                "DEFAULT_SCHEDULE_ENABLED": "reservations.schedule",
                "PAYMENT": "reservations.payment",
                CAPACITY_AXIS: "reservations.schedule",
            }
        ),
        prog="stapel-reservations-capabilities",
    )


if __name__ == "__main__":
    raise SystemExit(main())
