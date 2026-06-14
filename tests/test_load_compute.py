import math
from datetime import date

import pytest

from app.services.load_compute import (
    SetData,
    RunData,
    lift_tonnage,
    leg_sets_count,
    leg_tonnage,
    aggregate_lift,
    trimp,
    pace_s_per_m,
    pace_zone_multiplier,
    median_pace_from_runs,
    run_load,
    normalize,
    combined_load,
)


def make_set(muscle: str, weight: float, reps: int) -> SetData:
    return SetData(muscle_group=muscle, weight_kg=weight, reps=reps)


def make_run(duration_s: float, distance_m: float, avg_hr: float | None = None) -> RunData:
    return RunData(
        date=date(2024, 1, 1),
        duration_s=duration_s,
        distance_m=distance_m,
        avg_hr=avg_hr,
        resting_hr=60,
        max_hr=197,
    )


class TestLiftTonnage:
    def test_empty(self):
        assert lift_tonnage([]) == 0.0

    def test_single_set(self):
        assert lift_tonnage([make_set("chest", 100.0, 5)]) == 500.0

    def test_multiple_sets(self):
        sets = [make_set("chest", 80.0, 8), make_set("legs", 120.0, 5)]
        assert lift_tonnage(sets) == pytest.approx(1240.0)

    def test_bodyweight_zero_weight(self):
        assert lift_tonnage([make_set("chest", 0.0, 10)]) == 0.0


class TestLegSetsCount:
    def test_no_legs(self):
        sets = [make_set("chest", 100.0, 5), make_set("back", 80.0, 8)]
        assert leg_sets_count(sets) == 0

    def test_mixed(self):
        sets = [make_set("legs", 100.0, 5), make_set("chest", 80.0, 8), make_set("legs", 60.0, 10)]
        assert leg_sets_count(sets) == 2


class TestLegTonnage:
    def test_only_leg_sets(self):
        sets = [make_set("legs", 100.0, 5), make_set("legs", 80.0, 3)]
        assert leg_tonnage(sets) == pytest.approx(740.0)

    def test_excludes_non_legs(self):
        sets = [make_set("legs", 100.0, 5), make_set("chest", 100.0, 5)]
        assert leg_tonnage(sets) == pytest.approx(500.0)


class TestAggregateLift:
    def test_totals(self):
        sets = [make_set("legs", 100.0, 5), make_set("chest", 80.0, 8)]
        result = aggregate_lift(sets)
        assert result.tonnage_kg == pytest.approx(1140.0)
        assert result.sets_total == 2
        assert result.sets_legs == 1


class TestTrimp:
    def test_zero_duration(self):
        assert trimp(0.0, 150, 60, 197) == 0.0

    def test_at_resting_hr(self):
        assert trimp(30.0, 60, 60, 197) == 0.0

    def test_positive_value(self):
        result = trimp(60.0, 150, 60, 197)
        assert result > 0

    def test_higher_hr_means_more_load(self):
        low = trimp(60.0, 130, 60, 197)
        high = trimp(60.0, 170, 60, 197)
        assert high > low

    def test_known_value(self):
        delta_ratio = (150 - 60) / (197 - 60)
        expected = 60.0 * delta_ratio * 0.64 * math.exp(1.92 * delta_ratio)
        assert trimp(60.0, 150, 60, 197) == pytest.approx(expected, rel=1e-5)

    def test_invalid_hr_reserve(self):
        assert trimp(30.0, 150, 200, 200) == 0.0


class TestPaceSPerM:
    def test_zero_distance(self):
        assert pace_s_per_m(3600.0, 0.0) == 0.0

    def test_ten_km_in_one_hour(self):
        assert pace_s_per_m(3600.0, 10000.0) == pytest.approx(0.36)


class TestPaceZoneMultiplier:
    def test_easy_pace(self):
        assert pace_zone_multiplier(0.45, 0.36) == 1.0

    def test_hard_pace(self):
        assert pace_zone_multiplier(0.30, 0.36) == 2.0

    def test_moderate_pace(self):
        assert pace_zone_multiplier(0.36, 0.36) == 1.5

    def test_zero_median(self):
        from app.config import FALLBACK_PACE_MULTIPLIER
        assert pace_zone_multiplier(0.36, 0.0) == FALLBACK_PACE_MULTIPLIER


class TestMedianPace:
    def test_empty(self):
        assert median_pace_from_runs([]) is None

    def test_single_run(self):
        runs = [make_run(3600.0, 10000.0)]
        assert median_pace_from_runs(runs) == pytest.approx(0.36)

    def test_multiple_runs(self):
        runs = [make_run(3600.0, 10000.0), make_run(1800.0, 5000.0)]
        assert median_pace_from_runs(runs) == pytest.approx(0.36)


class TestRunLoad:
    def test_with_hr_uses_trimp(self):
        r = make_run(3600.0, 10000.0, avg_hr=150.0)
        result = run_load(r, None)
        expected = trimp(60.0, 150.0, 60, 197)
        assert result == pytest.approx(expected)

    def test_no_hr_no_median_uses_fallback(self):
        r = make_run(3600.0, 10000.0, avg_hr=None)
        from app.config import FALLBACK_PACE_MULTIPLIER
        result = run_load(r, None)
        assert result == pytest.approx(60.0 * FALLBACK_PACE_MULTIPLIER)

    def test_no_hr_with_median_uses_pace_zone(self):
        r = make_run(3600.0, 10000.0, avg_hr=None)
        median = 0.30
        result = run_load(r, median)
        assert result == pytest.approx(60.0 * 1.0)


class TestNormalize:
    def test_zero_value(self):
        assert normalize(0.0, 1000.0) == 0.0

    def test_at_max(self):
        assert normalize(1000.0, 1000.0) == pytest.approx(100.0)

    def test_above_max_capped(self):
        assert normalize(1500.0, 1000.0) == pytest.approx(100.0)

    def test_zero_max(self):
        assert normalize(500.0, 0.0) == 0.0

    def test_half_max(self):
        assert normalize(500.0, 1000.0) == pytest.approx(50.0)


class TestCombinedLoad:
    def test_both_zero(self):
        assert combined_load(0.0, 0.0, 1000.0, 100.0) == 0.0

    def test_both_at_max(self):
        assert combined_load(1000.0, 100.0, 1000.0, 100.0) == pytest.approx(200.0)

    def test_partial(self):
        result = combined_load(500.0, 50.0, 1000.0, 100.0)
        assert result == pytest.approx(100.0)
