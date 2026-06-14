import math
import statistics
from dataclasses import dataclass
from datetime import date

from app.config import (
    TRIMP_MALE_COEFFICIENT,
    PACE_EASY_RATIO_MIN,
    PACE_HARD_RATIO_MAX,
    PACE_ZONE_EASY_MULTIPLIER,
    PACE_ZONE_MODERATE_MULTIPLIER,
    PACE_ZONE_HARD_MULTIPLIER,
    FALLBACK_PACE_MULTIPLIER,
    LEG_MUSCLE_GROUP,
    ELEVATION_LOAD_FACTOR,
    ELEVATION_MULTIPLIER_CAP,
)


@dataclass(frozen=True)
class SetData:
    muscle_group: str
    weight_kg: float
    reps: int


@dataclass(frozen=True)
class RunData:
    date: date
    duration_s: float
    distance_m: float
    avg_hr: float | None
    resting_hr: int
    max_hr: int
    elevation_gain_m: float | None = None


@dataclass(frozen=True)
class DailyLiftData:
    tonnage_kg: float
    sets_total: int
    sets_legs: int
    tonnage_legs_kg: float


def lift_tonnage(sets: list[SetData]) -> float:
    return sum(s.weight_kg * s.reps for s in sets)


def leg_tonnage(sets: list[SetData]) -> float:
    return sum(s.weight_kg * s.reps for s in sets if s.muscle_group == LEG_MUSCLE_GROUP)


def leg_sets_count(sets: list[SetData]) -> int:
    return sum(1 for s in sets if s.muscle_group == LEG_MUSCLE_GROUP)


def aggregate_lift(sets: list[SetData]) -> DailyLiftData:
    return DailyLiftData(
        tonnage_kg=lift_tonnage(sets),
        sets_total=len(sets),
        sets_legs=leg_sets_count(sets),
        tonnage_legs_kg=leg_tonnage(sets),
    )


def trimp(duration_min: float, avg_hr: float, resting_hr: int, max_hr: int) -> float:
    hr_reserve = max_hr - resting_hr
    if hr_reserve <= 0:
        return 0.0
    delta_ratio = (avg_hr - resting_hr) / hr_reserve
    # Clamp so a bad sensor reading (HR above max or below resting) can't blow
    # up the exponential term.
    delta_ratio = max(0.0, min(1.0, delta_ratio))
    # Banister TRIMP. The 0.64 and the exponent coefficient are the published
    # male constants; the female value (1.67) isn't configurable yet.
    return duration_min * delta_ratio * 0.64 * math.exp(TRIMP_MALE_COEFFICIENT * delta_ratio)


def pace_s_per_m(duration_s: float, distance_m: float) -> float:
    if distance_m <= 0:
        return 0.0
    return duration_s / distance_m


def pace_zone_multiplier(run_pace: float, median_pace: float) -> float:
    if median_pace <= 0:
        return FALLBACK_PACE_MULTIPLIER
    # Pace is seconds per metre, so a ratio above 1 means slower than usual (easy)
    # and below 1 means faster (hard).
    ratio = run_pace / median_pace
    if ratio >= PACE_EASY_RATIO_MIN:
        return PACE_ZONE_EASY_MULTIPLIER
    if ratio <= PACE_HARD_RATIO_MAX:
        return PACE_ZONE_HARD_MULTIPLIER
    return PACE_ZONE_MODERATE_MULTIPLIER


def median_pace_from_runs(runs: list[RunData]) -> float | None:
    paces = [pace_s_per_m(r.duration_s, r.distance_m) for r in runs if r.distance_m > 0]
    if not paces:
        return None
    return statistics.median(paces)


def elevation_multiplier(distance_m: float, elevation_gain_m: float | None) -> float:
    if elevation_gain_m is None or elevation_gain_m <= 0 or distance_m <= 0:
        return 1.0
    # Scale load up with the gradient but cap it, so a short steep run can't run
    # away. Only applied to pace-based load: TRIMP already feels the hills via HR.
    return min(ELEVATION_MULTIPLIER_CAP, 1.0 + (elevation_gain_m / distance_m) * ELEVATION_LOAD_FACTOR)


def run_load(run: RunData, trailing_median_pace: float | None) -> float:
    duration_min = run.duration_s / 60.0
    if run.avg_hr is not None:
        return trimp(duration_min, run.avg_hr, run.resting_hr, run.max_hr)
    elevation = elevation_multiplier(run.distance_m, run.elevation_gain_m)
    if trailing_median_pace is not None and trailing_median_pace > 0:
        run_pace = pace_s_per_m(run.duration_s, run.distance_m)
        multiplier = pace_zone_multiplier(run_pace, trailing_median_pace)
        return duration_min * multiplier * elevation
    return duration_min * FALLBACK_PACE_MULTIPLIER * elevation


def normalize(value: float, max_value: float) -> float:
    if max_value <= 0:
        return 0.0
    return min(100.0, (value / max_value) * 100.0)


def combined_load(lift_tonnage_kg: float, run_load_val: float, max_lift: float, max_run: float) -> float:
    # Scale each modality to 0-100 against the user's own trailing max before
    # adding, so tonnage (thousands of kg) and run load (tens of TRIMP) carry
    # equal weight instead of tonnage swamping it. Result is 0-200.
    return normalize(lift_tonnage_kg, max_lift) + normalize(run_load_val, max_run)
