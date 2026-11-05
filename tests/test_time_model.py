"""The grid: rules, steps, exceptions, and the two DST transition days."""
import datetime as dt

import pytest

from stapel_reservations import slots

UTC = dt.timezone.utc


def schedule(*, tz="UTC", duration=60, step=None, rules=None, exceptions=None, **extra):
    rules = rules if rules is not None else [
        {"weekday": d, "start_local": "09:00", "end_local": "12:00"} for d in range(7)
    ]
    values = dict(
        capacity=1, lead_time_minutes=0, horizon_days=365, cancel_before_minutes=0, **extra
    )
    return slots.EffectiveSchedule(
        timezone=tz,
        duration_minutes=duration,
        slot_step_minutes=step or duration,
        weekly=slots.weekly_from_rules(rules),
        exceptions={d: slots.windows_from_list(w) for d, w in (exceptions or {}).items()},
        **values,
    )


def local_starts(sched, day):
    tz = sched.tz
    return [s.start.astimezone(tz).strftime("%H:%M") for s in slots.day_slots(sched, day)]


MONDAY = dt.date(2026, 6, 1)


class TestGrid:
    def test_slots_start_at_each_window_start_and_step(self):
        assert local_starts(schedule(), MONDAY) == ["09:00", "10:00", "11:00"]

    def test_a_slot_must_fit_the_window(self):
        sched = schedule(duration=90, step=30)
        assert local_starts(sched, MONDAY) == ["09:00", "09:30", "10:00", "10:30"]

    def test_several_windows_per_day(self):
        rules = [
            {"weekday": 0, "start_local": "14:00", "end_local": "16:00"},
            {"weekday": 0, "start_local": "09:00", "end_local": "10:00"},
        ]
        assert local_starts(schedule(rules=rules), MONDAY) == ["09:00", "14:00", "15:00"]

    def test_overlapping_rules_are_refused(self):
        rules = [
            {"weekday": 0, "start_local": "09:00", "end_local": "12:00"},
            {"weekday": 0, "start_local": "11:00", "end_local": "13:00"},
        ]
        with pytest.raises(slots.ScheduleInvalid) as exc:
            slots.weekly_from_rules(rules)
        assert exc.value.key == "schedule_rules_overlap"

    def test_touching_rules_are_not_an_overlap(self):
        rules = [
            {"weekday": 0, "start_local": "09:00", "end_local": "12:00"},
            {"weekday": 0, "start_local": "12:00", "end_local": "13:00"},
        ]
        assert local_starts(schedule(rules=rules), MONDAY) == ["09:00", "10:00", "11:00", "12:00"]

    def test_midnight_end(self):
        rules = [{"weekday": 0, "start_local": "22:00", "end_local": "24:00"}]
        assert local_starts(schedule(rules=rules), MONDAY) == ["22:00", "23:00"]

    def test_a_day_without_rules_has_no_slots(self):
        rules = [{"weekday": 1, "start_local": "09:00", "end_local": "10:00"}]
        assert slots.day_slots(schedule(rules=rules), MONDAY) == []

    def test_slot_end_is_start_plus_duration(self):
        slot = slots.day_slots(schedule(duration=45, step=60), MONDAY)[0]
        assert slot.end - slot.start == dt.timedelta(minutes=45)

    def test_invalid_timezone(self):
        with pytest.raises(slots.ScheduleInvalid) as exc:
            slots.zone("Mars/Olympus")
        assert exc.value.key == "schedule_invalid_timezone"

    def test_window_must_end_after_start(self):
        with pytest.raises(ValueError):
            slots.window("10:00", "10:00")


class TestExceptions:
    def test_an_empty_exception_closes_the_day(self):
        sched = schedule(exceptions={MONDAY: []})
        assert slots.day_slots(sched, MONDAY) == []
        assert slots.slot_at(sched, dt.datetime(2026, 6, 1, 9, tzinfo=UTC)) is None
        assert slots.slot_at(sched, dt.datetime(2026, 6, 1, 9, tzinfo=UTC), with_exceptions=False)

    def test_a_non_empty_exception_replaces_the_day(self):
        sched = schedule(exceptions={MONDAY: [{"start_local": "15:00", "end_local": "17:00"}]})
        assert local_starts(sched, MONDAY) == ["15:00", "16:00"]
        assert local_starts(sched, MONDAY + dt.timedelta(days=1)) == ["09:00", "10:00", "11:00"]


class TestTimezones:
    def test_rules_are_local_wall_clock(self):
        sched = schedule(tz="Asia/Tokyo")
        first = slots.day_slots(sched, MONDAY)[0]
        assert first.start == dt.datetime(2026, 6, 1, 0, 0, tzinfo=UTC)  # 09:00 JST

    def test_slot_at_finds_only_grid_starts(self):
        sched = schedule()
        assert slots.slot_at(sched, dt.datetime(2026, 6, 1, 10, tzinfo=UTC))
        assert slots.slot_at(sched, dt.datetime(2026, 6, 1, 10, 30, tzinfo=UTC)) is None

    def test_slots_between_is_half_open(self):
        sched = schedule()
        found = slots.slots_between(sched, dt.datetime(2026, 6, 1, 10, tzinfo=UTC),
                                    dt.datetime(2026, 6, 1, 11, tzinfo=UTC))
        assert [s.start.hour for s in found] == [10]


class TestDST:
    """Europe/Berlin: 2026-03-29 02:00 -> 03:00, 2026-10-25 03:00 -> 02:00."""

    NIGHT = [{"weekday": 6, "start_local": "01:00", "end_local": "04:00"}]
    SPRING = dt.date(2026, 3, 29)
    AUTUMN = dt.date(2026, 10, 25)

    def sched(self):
        return schedule(tz="Europe/Berlin", duration=30, rules=self.NIGHT)

    def test_spring_forward_skips_the_missing_hour(self):
        assert local_starts(self.sched(), self.SPRING) == ["01:00", "01:30", "03:00", "03:30"]

    def test_spring_forward_instants_are_real(self):
        starts = [s.start for s in slots.day_slots(self.sched(), self.SPRING)]
        assert starts[1] == dt.datetime(2026, 3, 29, 0, 30, tzinfo=UTC)  # 01:30 CET
        assert starts[2] == dt.datetime(2026, 3, 29, 1, 0, tzinfo=UTC)   # 03:00 CEST

    def test_fall_back_takes_the_first_occurrence_once(self):
        found = slots.day_slots(self.sched(), self.AUTUMN)
        assert [s.start.astimezone(self.sched().tz).strftime("%H:%M") for s in found] == [
            "01:00", "01:30", "02:00", "02:30", "03:00", "03:30"]
        two_am = found[2].start
        assert two_am == dt.datetime(2026, 10, 25, 0, 0, tzinfo=UTC)  # 02:00 CEST, fold=0
        assert len({s.start for s in found}) == len(found)

    def test_a_normal_sunday_has_the_full_grid(self):
        """Inversion: the skip happens on the transition day only."""
        assert len(slots.day_slots(self.sched(), self.SPRING + dt.timedelta(days=7))) == 6

    def test_gap_instant_is_none_and_ambiguous_is_first(self):
        tz = self.sched().tz
        assert slots.local_instant(self.SPRING, 2 * 60 + 30, tz) is None
        first = slots.local_instant(self.AUTUMN, 2 * 60 + 30, tz)
        assert first == dt.datetime(2026, 10, 25, 0, 30, tzinfo=UTC)

    def test_booking_lookup_on_transition_days(self):
        sched = self.sched()
        assert slots.slot_at(sched, dt.datetime(2026, 3, 29, 1, 0, tzinfo=UTC))
        # 02:30 CET would be 01:30 UTC: on spring day that instant is 03:30 CEST, a real slot
        assert slots.slot_at(sched, dt.datetime(2026, 3, 29, 1, 30, tzinfo=UTC))
        # The second 02:00 (CET, 01:00 UTC) is not on the grid.
        assert slots.slot_at(sched, dt.datetime(2026, 10, 25, 1, 0, tzinfo=UTC)) is None


class TestOccupancy:
    def test_counts_overlaps_only(self):
        t = dt.datetime(2026, 6, 1, 9, tzinfo=UTC)
        h = dt.timedelta(hours=1)
        occ = slots.Occupancy([(t, t + h), (t + h, t + 2 * h), (t + h / 2, t + h + h / 2)])
        assert occ.holders(t, t + h) == 2
        assert occ.holders(t + 2 * h, t + 3 * h) == 0
        assert occ.holders(t - h, t) == 0
