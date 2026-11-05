"""Django system checks for stapel-reservations.

- E001  ``BOOKABLE_TYPES`` is empty: a booking site with nothing to book.
- E003  a ``BOOKABLE_TYPES`` entry is not ``{"resolve": "<function>"}``.
- W001  a registered resolver is not reachable on this transport.
- E002 / W002  ``PAYMENT="mock"`` outside / inside the prototype posture stage.
- E004  ``PAYMENT`` names no known provider.
- E005  ``DEFAULT_SCHEDULE`` is not a valid schedule (it would 500 every read).
"""
from django.core import checks
from django.core.exceptions import ImproperlyConfigured


@checks.register(checks.Tags.compatibility)
def check_bookable_types(app_configs, **kwargs):
    from .conf import reservations_settings
    from .registry import get_bookable_types

    raw = reservations_settings.BOOKABLE_TYPES
    if raw is not None and not isinstance(raw, dict):
        return [checks.Error(
            "STAPEL_RESERVATIONS['BOOKABLE_TYPES'] must be a dict of "
            "{type_name: {'resolve': '<comm function>'} | None}.",
            id="stapel_reservations.E003",
        )]
    types = get_bookable_types()
    if not types:
        return [checks.Error(
            "STAPEL_RESERVATIONS['BOOKABLE_TYPES'] is empty: nothing can be booked.",
            hint="Register a type, e.g. {'listing': {'resolve': "
                 "'listings.purchasables'}} (the stapel-booking preset does this), "
                 "or register_bookable_type() from your AppConfig.ready().",
            id="stapel_reservations.E001",
        )]
    findings = []
    from stapel_core.comm import function_unreachable_reason

    for name, entry in sorted(types.items()):
        if not isinstance(entry, dict) or not entry.get("resolve"):
            findings.append(checks.Error(
                f"STAPEL_RESERVATIONS['BOOKABLE_TYPES'][{name!r}] must be "
                "{'resolve': '<comm function name>'}.",
                id="stapel_reservations.E003",
            ))
            continue
        reason = function_unreachable_reason(str(entry["resolve"]))
        if reason:
            findings.append(checks.Warning(
                f"Bookable type {name!r}: resolver {entry['resolve']!r} is not "
                f"reachable here ({reason}). Bookings and schedule saves of this "
                "type will answer 503; slot reads still work.",
                id="stapel_reservations.W001",
            ))
    return findings


@checks.register(checks.Tags.compatibility)
def check_payment(app_configs, **kwargs):
    from stapel_core.django.presets import stage_finding

    from .conf import reservations_settings

    try:
        provider = reservations_settings.PAYMENT
    except ImproperlyConfigured as exc:
        return [checks.Error(str(exc), id="stapel_reservations.E004")]
    if getattr(provider, "name", "") != "mock":
        return []
    finding = checks.Error(
        "STAPEL_RESERVATIONS['PAYMENT'] is 'mock': every priced reservation is "
        "marked paid without any money moving.",
        hint="Use PAYMENT='none' or a real provider; the mock is for a "
             "prototype posture only.",
        id="stapel_reservations.E002",
    )
    return [stage_finding(finding, warning_id="stapel_reservations.W002")]


@checks.register(checks.Tags.compatibility)
def check_default_schedule(app_configs, **kwargs):
    from .serializers import ScheduleUpsertRequestSerializer
    from .services.schedules import build, default_values
    from .slots import ScheduleInvalid

    values = default_values()
    serializer = ScheduleUpsertRequestSerializer(data={**values, "exceptions": []})
    problem = None
    if not serializer.is_valid():
        problem = str(dict(serializer.errors))
    else:
        try:
            build(serializer.validated_data)
        except (ScheduleInvalid, ValueError, KeyError) as exc:
            problem = str(exc)
    if problem is None:
        return []
    return [checks.Error(
        f"STAPEL_RESERVATIONS['DEFAULT_SCHEDULE'] is not a valid schedule: {problem}",
        hint="It takes the PUT schedule/ body shape: timezone, duration_minutes, "
             "slot_step_minutes, capacity, lead_time_minutes, horizon_days, "
             "cancel_before_minutes, rules.",
        id="stapel_reservations.E005",
    )]
