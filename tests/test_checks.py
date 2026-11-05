"""System checks, each with the case that must fire and the one that must not."""
from django.core import checks

from stapel_reservations import checks as res_checks


def ids(findings):
    return [f.id for f in findings]


class TestBookableTypes:
    def test_empty_registry_is_e001(self, settings):
        settings.STAPEL_RESERVATIONS = {"BOOKABLE_TYPES": {}}
        assert ids(res_checks.check_bookable_types(None)) == ["stapel_reservations.E001"]

    def test_runtime_registration_counts(self, settings, bookables):
        from stapel_reservations.registry import register_bookable_type

        settings.STAPEL_RESERVATIONS = {"BOOKABLE_TYPES": {}}
        register_bookable_type("room", {"resolve": "reservations_test.bookables"})
        assert res_checks.check_bookable_types(None) == []

    def test_malformed_entry_is_e003(self, settings):
        settings.STAPEL_RESERVATIONS = {"BOOKABLE_TYPES": {"room": {"resolver": "typo"}}}
        assert ids(res_checks.check_bookable_types(None)) == ["stapel_reservations.E003"]

    def test_not_a_dict_is_e003(self, settings):
        settings.STAPEL_RESERVATIONS = {"BOOKABLE_TYPES": ["room"]}
        assert ids(res_checks.check_bookable_types(None)) == ["stapel_reservations.E003"]

    def test_unreachable_resolver_is_w001(self):
        assert ids(res_checks.check_bookable_types(None)) == ["stapel_reservations.W001"]

    def test_reachable_resolver_is_silent(self, bookables):
        assert res_checks.check_bookable_types(None) == []


class TestPaymentPosture:
    def _mock(self, settings, posture=None):
        settings.STAPEL_RESERVATIONS = {**settings.STAPEL_RESERVATIONS, "PAYMENT": "mock"}
        if posture is not None:
            settings.STAPEL_POSTURE = posture

    def test_none_is_silent(self):
        assert res_checks.check_payment(None) == []

    def test_mock_without_posture_is_e002(self, settings):
        self._mock(settings)
        findings = res_checks.check_payment(None)
        assert ids(findings) == ["stapel_reservations.E002"] and isinstance(findings[0], checks.Error)

    def test_mock_in_live_stage_is_e002(self, settings):
        self._mock(settings, {"PRESET": "public-space", "OPTIONS": {"stage": "live"}})
        assert ids(res_checks.check_payment(None)) == ["stapel_reservations.E002"]

    def test_mock_in_prototype_stage_is_w002(self, settings):
        self._mock(settings, {"PRESET": "public-space", "OPTIONS": {"stage": "prototype"}})
        findings = res_checks.check_payment(None)
        assert ids(findings) == ["stapel_reservations.W002"] and isinstance(findings[0], checks.Warning)

    def test_unknown_provider_is_e004(self, settings):
        settings.STAPEL_RESERVATIONS = {**settings.STAPEL_RESERVATIONS, "PAYMENT": "nope"}
        assert ids(res_checks.check_payment(None)) == ["stapel_reservations.E004"]


class TestDefaultSchedule:
    def test_shipped_default_is_valid(self):
        assert res_checks.check_default_schedule(None) == []

    def test_bad_timezone_is_e005(self, settings):
        settings.STAPEL_RESERVATIONS = {**settings.STAPEL_RESERVATIONS,
                                        "DEFAULT_SCHEDULE": {"timezone": "Mars/Base"}}
        assert ids(res_checks.check_default_schedule(None)) == ["stapel_reservations.E005"]

    def test_bad_bounds_are_e005(self, settings):
        settings.STAPEL_RESERVATIONS = {**settings.STAPEL_RESERVATIONS,
                                        "DEFAULT_SCHEDULE": {"capacity": 0}}
        assert ids(res_checks.check_default_schedule(None)) == ["stapel_reservations.E005"]
