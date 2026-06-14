from datetime import date, timedelta

import pytest

from app.services.flags import (
    Flag,
    DayLoadRecord,
    RunRecord,
    leg_run_conflict_flags,
    consecutive_high_load_flags,
    load_spike_flags,
    compute_all_flags,
)


def make_record(
    d: date,
    lift_tonnage: float = 0.0,
    lift_tonnage_legs: float = 0.0,
    sets_legs: int = 0,
    run_load: float = 0.0,
    combined: float = 0.0,
) -> DayLoadRecord:
    return DayLoadRecord(
        date=d,
        lift_tonnage_kg=lift_tonnage,
        lift_tonnage_legs=lift_tonnage_legs,
        lift_sets_legs=sets_legs,
        run_load=run_load,
        combined_load=combined,
    )


def make_run(d: date, distance_m: float) -> RunRecord:
    return RunRecord(start_time=None, distance_m=distance_m, start_date=d)


BASE_DATE = date(2024, 3, 1)


class TestLegRunConflict:
    def test_no_flags_on_empty(self):
        assert leg_run_conflict_flags([], []) == []

    def test_no_flag_when_leg_tonnage_below_threshold(self):
        records = [
            make_record(BASE_DATE + timedelta(i), lift_tonnage_legs=100.0, sets_legs=5)
            for i in range(10)
        ]
        runs = [make_run(BASE_DATE + timedelta(9), 10000.0)]
        flags = leg_run_conflict_flags(records, runs)
        assert flags == []

    def test_flag_when_high_leg_tonnage_followed_by_long_run(self):
        records = [
            make_record(BASE_DATE + timedelta(i), lift_tonnage_legs=100.0 + i * 50, sets_legs=5)
            for i in range(10)
        ]
        high_day = BASE_DATE + timedelta(9)
        runs = [make_run(high_day + timedelta(1), 9000.0)]
        flags = leg_run_conflict_flags(records, runs)
        assert len(flags) >= 1
        assert any(f.severity == "warning" for f in flags)

    def test_flag_message_reports_leg_tonnage(self):
        records = [
            make_record(BASE_DATE + timedelta(i), lift_tonnage_legs=100.0 + i * 50, sets_legs=5)
            for i in range(10)
        ]
        high_day = BASE_DATE + timedelta(9)
        runs = [make_run(high_day, 9000.0)]
        flags = leg_run_conflict_flags(records, runs)
        assert any("leg tonnage" in f.message for f in flags)

    def test_no_flag_when_run_below_distance_threshold(self):
        records = [
            make_record(BASE_DATE + timedelta(i), lift_tonnage_legs=100.0 + i * 50, sets_legs=5)
            for i in range(10)
        ]
        high_day = BASE_DATE + timedelta(9)
        runs = [make_run(high_day, 5000.0)]
        flags = leg_run_conflict_flags(records, runs)
        assert flags == []


class TestConsecutiveHighLoad:
    def test_no_flags_on_empty(self):
        assert consecutive_high_load_flags([]) == []

    def test_flag_on_three_consecutive_days(self):
        records = []
        for i in range(35):
            records.append(make_record(BASE_DATE + timedelta(i), combined=50.0))
        for i in range(35, 38):
            records.append(make_record(BASE_DATE + timedelta(i), combined=90.0))
        flags = consecutive_high_load_flags(records)
        assert len(flags) >= 1

    def test_no_flag_on_two_consecutive_days(self):
        records = []
        for i in range(35):
            records.append(make_record(BASE_DATE + timedelta(i), combined=50.0))
        for i in range(35, 37):
            records.append(make_record(BASE_DATE + timedelta(i), combined=90.0))
        records.append(make_record(BASE_DATE + timedelta(37), combined=10.0))
        flags = consecutive_high_load_flags(records)
        assert flags == []

    def test_one_flag_per_contiguous_streak(self):
        records = []
        for i in range(35):
            records.append(make_record(BASE_DATE + timedelta(i), combined=50.0))
        for i in range(35, 42):
            records.append(make_record(BASE_DATE + timedelta(i), combined=90.0))
        flags = consecutive_high_load_flags(records)
        assert len(flags) == 1

    def test_two_separate_streaks_produce_two_flags(self):
        records = []
        for i in range(35):
            records.append(make_record(BASE_DATE + timedelta(i), combined=50.0))
        for i in range(35, 38):
            records.append(make_record(BASE_DATE + timedelta(i), combined=90.0))
        records.append(make_record(BASE_DATE + timedelta(38), combined=10.0))
        for i in range(39, 42):
            records.append(make_record(BASE_DATE + timedelta(i), combined=90.0))
        flags = consecutive_high_load_flags(records)
        assert len(flags) == 2

    def test_no_flag_during_warmup_window(self):
        # recompute forces combined_load to zero for the first week of history.
        # Steady load afterwards must not be flagged just because those warmup
        # zeros drag the early trailing average down.
        records = [make_record(BASE_DATE + timedelta(i), combined=0.0) for i in range(7)]
        records += [make_record(BASE_DATE + timedelta(i), combined=50.0) for i in range(7, 47)]
        flags = consecutive_high_load_flags(records)
        assert flags == []

    def test_flag_after_warmup_for_real_spike(self):
        # A genuine spike once a full 28-day window has accumulated past the
        # warmup should still flag.
        records = [make_record(BASE_DATE + timedelta(i), combined=0.0) for i in range(7)]
        records += [make_record(BASE_DATE + timedelta(i), combined=50.0) for i in range(7, 42)]
        records += [make_record(BASE_DATE + timedelta(i), combined=90.0) for i in range(42, 45)]
        flags = consecutive_high_load_flags(records)
        assert len(flags) >= 1
        assert all(f.date >= BASE_DATE + timedelta(7 + 28) for f in flags)


class TestLoadSpike:
    def test_no_flags_on_empty(self):
        assert load_spike_flags([]) == []

    def test_flag_on_spike(self):
        records = []
        for i in range(35):
            records.append(make_record(BASE_DATE + timedelta(i), combined=50.0))
        for i in range(35, 42):
            records.append(make_record(BASE_DATE + timedelta(i), combined=100.0))
        flags = load_spike_flags(records)
        assert len(flags) == 1
        assert flags[0].severity == "info"
        assert flags[0].disclaimer != ""

    def test_no_flag_within_threshold(self):
        records = []
        for i in range(42):
            records.append(make_record(BASE_DATE + timedelta(i), combined=50.0))
        flags = load_spike_flags(records)
        assert flags == []


class TestComputeAllFlags:
    def test_returns_combined_flags(self):
        records = []
        for i in range(42):
            records.append(make_record(BASE_DATE + timedelta(i), combined=50.0))
        flags = compute_all_flags(records, [])
        assert isinstance(flags, list)
        assert all(isinstance(f, Flag) for f in flags)
