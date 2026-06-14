import statistics
from dataclasses import dataclass
from datetime import date, timedelta

from app.config import (
    FLAG_LEG_PERCENTILE,
    FLAG_LEG_RUN_DISTANCE_THRESHOLD_M,
    FLAG_LOAD_SPIKE_WINDOW_DAYS,
    FLAG_LOAD_SPIKE_ACUTE_DAYS,
    FLAG_LOAD_SPIKE_THRESHOLD,
    FLAG_CONSECUTIVE_HIGH_DAYS,
)

SPIKE_DISCLAIMER = (
    "Acute to chronic workload ratios are scientifically contested. "
    "This is informational only."
)


@dataclass(frozen=True)
class Flag:
    date: date
    severity: str
    message: str
    disclaimer: str = ""


@dataclass(frozen=True)
class DayLoadRecord:
    date: date
    lift_tonnage_kg: float
    lift_tonnage_legs: float
    lift_sets_legs: int
    run_load: float
    combined_load: float


@dataclass(frozen=True)
class RunRecord:
    start_time: object
    distance_m: float
    start_date: date


def leg_run_conflict_flags(
    records: list[DayLoadRecord],
    runs: list[RunRecord],
) -> list[Flag]:
    if not records:
        return []

    leg_tonnages = [r.lift_tonnage_legs for r in records if r.lift_sets_legs > 0]
    if len(leg_tonnages) < 2:
        return []

    threshold = _percentile(leg_tonnages, FLAG_LEG_PERCENTILE)
    run_map: dict[date, list[RunRecord]] = {}
    for run in runs:
        run_map.setdefault(run.start_date, []).append(run)

    flags: list[Flag] = []
    for record in records:
        if record.lift_sets_legs == 0 or record.lift_tonnage_legs <= threshold:
            continue
        # "Within 24 hours" of a leg-heavy day, in practice: a run that day or
        # the next. Daily aggregates have no finer resolution than the date.
        next_day = record.date + timedelta(days=1)
        candidate_runs = run_map.get(record.date, []) + run_map.get(next_day, [])
        for run in candidate_runs:
            if run.distance_m >= FLAG_LEG_RUN_DISTANCE_THRESHOLD_M:
                flags.append(Flag(
                    date=record.date,
                    severity="warning",
                    message=(
                        f"High leg tonnage ({record.lift_tonnage_legs:.0f} kg) followed by "
                        f"a run of {run.distance_m / 1000:.1f} km within 24 hours."
                    ),
                ))
                break

    return flags


def _calendar_loads(records: list[DayLoadRecord], start: date, end: date) -> list[float]:
    if not records:
        return []
    record_map = {r.date: r.combined_load for r in records}
    first_day = min(record_map)
    result = []
    d = max(start, first_day)
    while d < end:
        result.append(record_map.get(d, 0.0))
        d += timedelta(days=1)
    return result


def consecutive_high_load_flags(records: list[DayLoadRecord]) -> list[Flag]:
    if len(records) < FLAG_CONSECUTIVE_HIGH_DAYS + FLAG_LOAD_SPIKE_WINDOW_DAYS:
        return []

    sorted_records = sorted(records, key=lambda r: r.date)
    record_map = {r.date: r.combined_load for r in sorted_records}

    # The daily-load recompute forces combined_load to zero for the first week
    # of history. Until a full 28-day window has passed since the first real
    # load, those warmup zeros drag the trailing average toward zero and almost
    # any day beats it, producing bogus long streaks. Skip that window.
    nonzero = [r for r in sorted_records if r.combined_load > 0]
    if not nonzero:
        return []
    established_date = nonzero[0].date + timedelta(days=FLAG_LOAD_SPIKE_WINDOW_DAYS)

    flags: list[Flag] = []
    i = 0

    while i < len(sorted_records):
        record = sorted_records[i]
        if record.date < established_date:
            i += 1
            continue
        window_start = record.date - timedelta(days=FLAG_LOAD_SPIKE_WINDOW_DAYS)
        trailing = _calendar_loads(sorted_records, window_start, record.date)
        if not any(t > 0 for t in trailing):
            i += 1
            continue
        avg = statistics.mean(trailing)

        streak = 0
        d = record.date
        while True:
            load = record_map.get(d, 0.0)
            if load <= avg:
                break
            streak += 1
            d += timedelta(days=1)

        if streak >= FLAG_CONSECUTIVE_HIGH_DAYS:
            flags.append(Flag(
                date=record.date,
                severity="warning",
                message=(
                    f"Combined load exceeded the trailing 28-day average "
                    f"({avg:.1f}) for {streak} consecutive days."
                ),
            ))
            while i < len(sorted_records) and sorted_records[i].date < d:
                i += 1
        else:
            i += 1

    return flags


def load_spike_flags(records: list[DayLoadRecord]) -> list[Flag]:
    if not records:
        return []

    sorted_records = sorted(records, key=lambda r: r.date)
    latest_date = sorted_records[-1].date

    acute_start = latest_date - timedelta(days=FLAG_LOAD_SPIKE_ACUTE_DAYS - 1)
    chronic_end = acute_start - timedelta(days=1)
    chronic_start = chronic_end - timedelta(days=FLAG_LOAD_SPIKE_WINDOW_DAYS - FLAG_LOAD_SPIKE_ACUTE_DAYS - 1)

    acute_records = [r for r in sorted_records if r.date >= acute_start]
    chronic_records = [r for r in sorted_records if chronic_start <= r.date <= chronic_end]

    if not chronic_records:
        return []

    chronic_total = sum(r.combined_load for r in chronic_records)
    chronic_weeks = (FLAG_LOAD_SPIKE_WINDOW_DAYS - FLAG_LOAD_SPIKE_ACUTE_DAYS) / 7
    if chronic_weeks <= 0:
        return []
    chronic_weekly_avg = chronic_total / chronic_weeks

    if chronic_weekly_avg <= 0:
        return []

    acute_total = sum(r.combined_load for r in acute_records)
    ratio = (acute_total - chronic_weekly_avg) / chronic_weekly_avg

    if ratio > FLAG_LOAD_SPIKE_THRESHOLD:
        return [Flag(
            date=latest_date,
            severity="info",
            message=(
                f"Current 7-day load ({acute_total:.1f}) exceeds the chronic "
                f"weekly average ({chronic_weekly_avg:.1f}) by {ratio * 100:.0f}%."
            ),
            disclaimer=SPIKE_DISCLAIMER,
        )]

    return []


def compute_all_flags(
    records: list[DayLoadRecord],
    runs: list[RunRecord],
) -> list[Flag]:
    return (
        leg_run_conflict_flags(records, runs)
        + consecutive_high_load_flags(records)
        + load_spike_flags(records)
    )


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    idx = (pct / 100.0) * (len(sorted_vals) - 1)
    lower = int(idx)
    upper = min(lower + 1, len(sorted_vals) - 1)
    frac = idx - lower
    return sorted_vals[lower] * (1 - frac) + sorted_vals[upper] * frac
