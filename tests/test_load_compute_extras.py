from datetime import date

from app.services.load_compute import RunData, elevation_multiplier, run_load


def make_run(
    duration_s: float,
    distance_m: float,
    avg_hr: float | None = None,
    elevation_gain_m: float | None = None,
) -> RunData:
    return RunData(
        date=date(2024, 1, 1),
        duration_s=duration_s,
        distance_m=distance_m,
        avg_hr=avg_hr,
        resting_hr=60,
        max_hr=197,
        elevation_gain_m=elevation_gain_m,
    )


class TestElevationMultiplier:
    def test_no_elevation_is_neutral(self):
        assert elevation_multiplier(10000, None) == 1.0
        assert elevation_multiplier(10000, 0) == 1.0

    def test_zero_distance_is_neutral(self):
        assert elevation_multiplier(0, 500) == 1.0

    def test_gradient_increases_multiplier(self):
        # 100 m gain over 10 km = 1% gradient -> 1 + 0.01*6 = 1.06
        assert elevation_multiplier(10000, 100) == 1.06

    def test_multiplier_is_capped(self):
        # huge gain would exceed cap; clamp to 1.4
        assert elevation_multiplier(1000, 10000) == 1.4


class TestRunLoadElevation:
    def test_pace_load_scaled_by_elevation(self):
        flat = run_load(make_run(3600, 10000, elevation_gain_m=0), trailing_median_pace=0.36)
        hilly = run_load(make_run(3600, 10000, elevation_gain_m=100), trailing_median_pace=0.36)
        assert hilly > flat
        assert hilly == flat * 1.06

    def test_hr_load_ignores_elevation(self):
        flat = run_load(make_run(3600, 10000, avg_hr=150, elevation_gain_m=0), None)
        hilly = run_load(make_run(3600, 10000, avg_hr=150, elevation_gain_m=500), None)
        assert flat == hilly

    def test_fallback_load_scaled_by_elevation(self):
        flat = run_load(make_run(3600, 10000, elevation_gain_m=0), trailing_median_pace=None)
        hilly = run_load(make_run(3600, 10000, elevation_gain_m=100), trailing_median_pace=None)
        assert hilly == flat * 1.06
