import logging
from datetime import datetime, date, timedelta, timezone, tzinfo
from collections import defaultdict

from app import db
from app.models import Workout, ExerciseSet, Run, DailyLoad, UserSettings
from app.services.hevy_client import WorkoutSource, HevyClient, HevyApiError, HevyAuthError
from app.services.muscle_mapping import resolve as resolve_muscle
from app.services.load_compute import (
    SetData,
    RunData,
    DailyLiftData,
    aggregate_lift,
    run_load,
    combined_load,
    median_pace_from_runs,
)
from zoneinfo import ZoneInfo

from app.config import (
    TRAILING_DAYS,
    DEFAULT_RESTING_HR,
    DEFAULT_AGE,
    MAX_HR_BASE,
    DEFAULT_TIMEZONE,
    COMBINED_LOAD_MIN_HISTORY_DAYS,
)

logger = logging.getLogger(__name__)


def sync_workouts(source: WorkoutSource) -> tuple[int, int]:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    synced = 0
    skipped = 0

    for raw in source.fetch_all_workouts():
        workout, was_skipped = _upsert_workout(raw, now)
        if workout is not None:
            synced += 1
        elif was_skipped:
            skipped += 1

    db.session.commit()
    return synced, skipped


def sync_from_api(api_key: str) -> tuple[int, int, str | None]:
    client = HevyClient(api_key)
    settings = UserSettings.query.first()

    try:
        synced, skipped = sync_workouts(client)
    except HevyAuthError as exc:
        return 0, 0, str(exc)
    except HevyApiError as exc:
        return 0, 0, str(exc)

    if synced > 0:
        _recompute_daily_load(settings)

    return synced, skipped, None


def recompute_all(settings: UserSettings | None = None) -> None:
    if settings is None:
        settings = UserSettings.query.first()
    _recompute_daily_load(settings)


def _upsert_workout(raw: dict, synced_at: datetime) -> tuple[Workout | None, bool]:
    hevy_id = raw.get("id")
    if not isinstance(hevy_id, str) or not hevy_id:
        return None, False

    start_time = _parse_dt(raw.get("start_time"))
    end_time = _parse_dt(raw.get("end_time"))
    if start_time is None or end_time is None:
        logger.warning(
            "Skipping workout %s: unparseable timestamps start=%r end=%r",
            hevy_id,
            raw.get("start_time"),
            raw.get("end_time"),
        )
        return None, True

    title = raw.get("title") or "Untitled"
    if not isinstance(title, str):
        title = "Untitled"

    existing = Workout.query.filter_by(hevy_id=hevy_id).first()
    if existing:
        existing.title = title
        existing.start_time = start_time
        existing.end_time = end_time
        existing.synced_at = synced_at
        workout = existing
        ExerciseSet.query.filter_by(workout_id=existing.id).delete()
    else:
        workout = Workout(
            hevy_id=hevy_id,
            title=title,
            start_time=start_time,
            end_time=end_time,
            synced_at=synced_at,
        )
        db.session.add(workout)
        db.session.flush()

    exercises = raw.get("exercises")
    if isinstance(exercises, list):
        for exercise in exercises:
            _upsert_sets(exercise, workout.id)

    return workout, False


def _upsert_sets(exercise: dict, workout_id: int) -> None:
    if not isinstance(exercise, dict):
        return
    exercise_name = exercise.get("title") or exercise.get("name") or ""
    if not isinstance(exercise_name, str):
        return
    exercise_name = exercise_name.strip()
    if not exercise_name:
        return

    muscle_group = resolve_muscle(exercise_name)
    sets = exercise.get("sets")
    if not isinstance(sets, list):
        return

    for raw_set in sets:
        if not isinstance(raw_set, dict):
            continue
        weight_kg = raw_set.get("weight_kg")
        reps = raw_set.get("reps")
        if not isinstance(weight_kg, (int, float)) or not isinstance(reps, int):
            continue
        if weight_kg < 0 or reps <= 0:
            continue

        rpe_raw = raw_set.get("rpe")
        rpe = float(rpe_raw) if isinstance(rpe_raw, (int, float)) else None
        set_type = raw_set.get("set_type") or "normal"
        if not isinstance(set_type, str):
            set_type = "normal"

        db.session.add(ExerciseSet(
            workout_id=workout_id,
            exercise_name=exercise_name,
            muscle_group=muscle_group,
            weight_kg=float(weight_kg),
            reps=reps,
            rpe=rpe,
            set_type=set_type,
        ))


def _hr_params(settings: UserSettings | None) -> tuple[int, int]:
    resting_hr = DEFAULT_RESTING_HR
    if settings and settings.resting_hr:
        resting_hr = settings.resting_hr
    if settings and settings.max_hr_override:
        return resting_hr, settings.max_hr_override
    age = settings.age if settings and settings.age else DEFAULT_AGE
    return resting_hr, MAX_HR_BASE - age


def _user_tz(settings: UserSettings | None) -> tzinfo:
    name = settings.timezone if settings and settings.timezone else DEFAULT_TIMEZONE
    try:
        return ZoneInfo(name)
    except (KeyError, ValueError):
        pass
    # If the configured name failed, the default may fail too when the tz
    # database is missing entirely (ZoneInfoNotFoundError is a KeyError).
    # Fall back to UTC so a recompute still runs instead of crashing.
    try:
        return ZoneInfo(DEFAULT_TIMEZONE)
    except (KeyError, ValueError):
        return timezone.utc


def _local_date(dt: datetime, tz: tzinfo) -> date:
    return dt.replace(tzinfo=timezone.utc).astimezone(tz).date()


def _recompute_daily_load(settings: UserSettings | None) -> None:
    resting_hr, max_hr = _hr_params(settings)
    tz = _user_tz(settings)

    all_runs = Run.query.order_by(Run.start_time).all()
    lift_by_date = _aggregate_lift_by_date(tz)
    run_by_date = _aggregate_run_by_date(all_runs, resting_hr, max_hr, tz)

    all_dates = sorted(set(lift_by_date.keys()) | set(run_by_date.keys()))
    if not all_dates:
        DailyLoad.query.delete()
        db.session.commit()
        return

    DailyLoad.query.filter(DailyLoad.date.notin_(all_dates)).delete(synchronize_session=False)

    raw_loads: dict[date, tuple[DailyLiftData, float]] = {}
    for d in all_dates:
        lift = lift_by_date.get(d, DailyLiftData(0.0, 0, 0, 0.0))
        run = run_by_date.get(d, 0.0)
        raw_loads[d] = (lift, run)

    for d in all_dates:
        window_start = d - timedelta(days=TRAILING_DAYS)
        trailing_lifts = [raw_loads[td][0].tonnage_kg for td in all_dates if window_start <= td < d]
        trailing_runs = [raw_loads[td][1] for td in all_dates if window_start <= td < d]

        max_lift = max(trailing_lifts) if trailing_lifts else raw_loads[d][0].tonnage_kg
        max_run = max(trailing_runs) if trailing_runs else raw_loads[d][1]

        lift_data, run_load_val = raw_loads[d]
        # Hold combined load at zero until a week of history exists: before that
        # the trailing max is tiny and would make early days look maxed out.
        if len(trailing_lifts) < COMBINED_LOAD_MIN_HISTORY_DAYS:
            c_load = 0.0
        else:
            c_load = combined_load(lift_data.tonnage_kg, run_load_val, max_lift or 1.0, max_run or 1.0)

        existing = DailyLoad.query.filter_by(date=d).first()
        if existing:
            existing.lift_tonnage_kg = lift_data.tonnage_kg
            existing.lift_tonnage_legs = lift_data.tonnage_legs_kg
            existing.lift_sets_total = lift_data.sets_total
            existing.lift_sets_legs = lift_data.sets_legs
            existing.run_load = run_load_val
            existing.combined_load = c_load
        else:
            db.session.add(DailyLoad(
                date=d,
                lift_tonnage_kg=lift_data.tonnage_kg,
                lift_tonnage_legs=lift_data.tonnage_legs_kg,
                lift_sets_total=lift_data.sets_total,
                lift_sets_legs=lift_data.sets_legs,
                run_load=run_load_val,
                combined_load=c_load,
            ))

    db.session.commit()


def _aggregate_lift_by_date(tz: tzinfo) -> dict[date, DailyLiftData]:
    all_sets = ExerciseSet.query.join(Workout).all()
    by_date: dict[date, list[SetData]] = defaultdict(list)
    for s in all_sets:
        d = _local_date(s.workout.start_time, tz)
        by_date[d].append(SetData(s.muscle_group, s.weight_kg, s.reps))
    return {d: aggregate_lift(sets) for d, sets in by_date.items()}


def _aggregate_run_by_date(runs: list, resting_hr: int, max_hr: int, tz: tzinfo) -> dict[date, float]:
    by_date: dict[date, float] = defaultdict(float)
    for i, run in enumerate(runs):
        cutoff = run.start_time - timedelta(days=TRAILING_DAYS)
        trailing = [
            RunData(
                _local_date(r.start_time, tz),
                r.duration_s,
                r.distance_m,
                r.avg_hr,
                resting_hr,
                max_hr,
                r.elevation_gain_m,
            )
            for r in runs[:i]
            if r.start_time >= cutoff
        ]
        median = median_pace_from_runs(trailing)
        run_data = RunData(
            _local_date(run.start_time, tz),
            run.duration_s,
            run.distance_m,
            run.avg_hr,
            resting_hr,
            max_hr,
            run.elevation_gain_m,
        )
        load = run_load(run_data, median)
        run.load = load
        by_date[run_data.date] += load
    return dict(by_date)


def _parse_dt(value: object) -> datetime | None:
    # Timestamps are stored naive in UTC, so anything with an offset (or a Z) is
    # converted to UTC and stripped, keeping every row on the same clock.
    if not isinstance(value, str) or not value:
        return None
    normalized = value
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except ValueError:
        return None
