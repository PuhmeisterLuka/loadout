"""Seed the database with realistic demo data for screenshots.

This does NOT touch the Hevy API. It builds synthetic workouts and runs,
feeds the workouts through the same sync pipeline the CSV importer uses
(so muscle resolution, upsert and dedup behave identically), inserts the
runs, then runs the real daily-load recompute. Every number, chart and
flag you see afterwards is produced by the app's own logic.

Usage (from the loadout/ directory, venv active):

    python seed_demo.py            # add demo data (keeps any existing data)
    python seed_demo.py --reset    # remove previous demo data first, then seed
    python seed_demo.py --weeks 16 # change how much history to generate

Demo rows are tagged so --reset only ever removes demo data:
    workouts.hevy_id      starts with "demo-"
    runs.source_filename  starts with "demo_"
"""

import argparse
import hashlib
import random
from datetime import datetime, timedelta, time
from zoneinfo import ZoneInfo

from app import create_app, db
from app.models import Workout, Run
from app.services.hevy_client import WorkoutSource
from app.services.hevy_sync import sync_workouts, recompute_all
from app.config import DEFAULT_TIMEZONE

DEMO_WORKOUT_PREFIX = "demo-"
DEMO_RUN_PREFIX = "demo_"
TZ = ZoneInfo(DEFAULT_TIMEZONE)

# Exercise palette. Every name here exists in seed/muscle_groups.json, so
# nothing resolves to "other". (name, base_weight_kg, reps_low, reps_high)
PUSH = [
    ("Bench Press (Barbell)", 80, 5, 8),
    ("Incline Bench Press (Dumbbell)", 30, 8, 12),
    ("Overhead Press (Barbell)", 50, 5, 8),
    ("Lateral Raise (Dumbbell)", 12, 12, 15),
    ("Tricep Pushdown (Cable)", 30, 10, 15),
]
PULL = [
    ("Bent Over Row (Barbell)", 70, 6, 10),
    ("Lat Pulldown (Cable)", 60, 8, 12),
    ("Seated Row (Cable)", 65, 8, 12),
    ("Bicep Curl (Dumbbell)", 14, 10, 12),
    ("Hammer Curl (Dumbbell)", 14, 10, 12),
]
LEGS = [
    ("Squat (Barbell)", 110, 4, 6),
    ("Leg Press", 200, 8, 12),
    ("Romanian Deadlift (Barbell)", 90, 6, 10),
    ("Leg Extension (Machine)", 60, 12, 15),
    ("Standing Calf Raise (Machine)", 80, 12, 15),
]
UPPER = [
    ("Incline Bench Press (Barbell)", 70, 6, 8),
    ("Pull Up", 0, 6, 10),
    ("Seated Overhead Press (Dumbbell)", 24, 8, 10),
    ("Chest Fly (Cable)", 18, 12, 15),
    ("Skull Crusher (Barbell)", 35, 8, 12),
]
LOWER = [
    ("Front Squat (Barbell)", 80, 4, 6),
    ("Bulgarian Split Squat", 24, 8, 10),
    ("Leg Curl (Machine)", 50, 10, 12),
    ("Hanging Leg Raise", 0, 10, 15),
    ("Plank", 0, 1, 1),
]

# weekday index -> (title, exercise list). 5 training days, Wed + Sun rest.
WEEK_TEMPLATE = {
    0: ("Push", PUSH),
    1: ("Pull", PULL),
    2: ("Legs", LEGS),
    3: ("Upper", UPPER),
    4: ("Lower", LOWER),
}


def _utc_naive(local_date, hour=10, minute=0):
    """Local wall-clock time -> naive UTC, so timezone bucketing lands on local_date."""
    aware_local = datetime.combine(local_date, time(hour, minute), tzinfo=TZ)
    return aware_local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)


def _build_workout(local_date, title, exercises, intensity=1.0, rng=None):
    rng = rng or random
    start = _utc_naive(local_date, hour=10)
    end = start + timedelta(minutes=rng.randint(55, 80))
    ex_payload = []
    for name, base_w, rlo, rhi in exercises:
        sets = []
        n_sets = rng.randint(3, 4)
        for _ in range(n_sets):
            w = round(base_w * intensity * rng.uniform(0.95, 1.05))
            reps = rng.randint(rlo, rhi)
            s = {"weight_kg": float(w), "reps": int(reps), "set_type": "normal"}
            if rng.random() < 0.4:
                s["rpe"] = float(rng.choice([7.0, 7.5, 8.0, 8.5, 9.0]))
            sets.append(s)
        ex_payload.append({"title": name, "sets": sets})
    return {
        "id": f"{DEMO_WORKOUT_PREFIX}{local_date.isoformat()}-{title.lower()}",
        "title": f"{title} Day",
        "start_time": start.isoformat() + "Z",
        "end_time": end.isoformat() + "Z",
        "exercises": ex_payload,
    }


def _make_run(local_date, distance_km, rng):
    """Insert a Run row directly (runs come from file upload, not the workout source)."""
    distance_m = distance_km * 1000
    pace_s_per_km = rng.uniform(300, 345)  # ~5:00-5:45 /km
    duration_s = distance_m / 1000 * pace_s_per_km
    avg_hr = rng.uniform(140, 168)
    max_hr = avg_hr + rng.uniform(8, 18)
    elev = rng.uniform(20, 140)
    fname = f"{DEMO_RUN_PREFIX}{local_date.isoformat()}_{int(distance_km)}k.gpx"
    fhash = hashlib.sha1(fname.encode()).hexdigest()
    return Run(
        source_filename=fname,
        file_hash=fhash,
        start_time=_utc_naive(local_date, hour=7, minute=30),
        duration_s=round(duration_s, 1),
        distance_m=round(distance_m, 1),
        avg_hr=round(avg_hr, 1),
        max_hr=round(max_hr, 1),
        elevation_gain_m=round(elev, 1),
    )


class _ListSource(WorkoutSource):
    def __init__(self, workouts):
        self._workouts = workouts

    def fetch_all_workouts(self):
        yield from self._workouts


def _delete_demo_data():
    runs = Run.query.filter(Run.source_filename.like(f"{DEMO_RUN_PREFIX}%")).all()
    for r in runs:
        db.session.delete(r)
    workouts = Workout.query.filter(Workout.hevy_id.like(f"{DEMO_WORKOUT_PREFIX}%")).all()
    for w in workouts:  # ExerciseSet rows cascade-delete with the workout
        db.session.delete(w)
    db.session.commit()
    return len(workouts), len(runs)


def seed(weeks: int, reset: bool):
    rng = random.Random(42)  # deterministic: same data every run -> reproducible screenshots
    app = create_app()
    with app.app_context():
        if reset:
            dw, dr = _delete_demo_data()
            print(f"Reset: removed {dw} demo workouts and {dr} demo runs.")

        today = datetime.now(TZ).date()
        start_date = today - timedelta(days=weeks * 7)

        workouts = []
        runs = []

        # Walk every day in the window and apply the weekly template.
        d = start_date
        while d <= today:
            wd = d.weekday()
            if wd in WEEK_TEMPLATE:
                title, exercises = WEEK_TEMPLATE[wd]
                # mild upward trend across the block so the tonnage chart isn't flat
                trend = 1.0 + 0.0015 * (d - start_date).days
                workouts.append(_build_workout(d, title, exercises, intensity=trend, rng=rng))
            # ~2 runs/week: Tuesday and Saturday
            if wd == 1:
                runs.append(_make_run(d, rng.choice([6, 7, 8]), rng))
            if wd == 5:
                runs.append(_make_run(d, rng.choice([10, 12, 14]), rng))
            d += timedelta(days=1)

        # --- Engineered event 1: leg/run conflict, ~5 weeks ago ---
        # Heavy leg day, then a 10 km run the next morning. Drives flag 1.
        conflict_day = today - timedelta(days=35)
        # snap to the most recent Leg day (weekday 2) on/before that date
        while conflict_day.weekday() != 2:
            conflict_day -= timedelta(days=1)
        workouts = [w for w in workouts if not w["id"].endswith(f"{conflict_day.isoformat()}-legs")]
        workouts.append(_build_workout(conflict_day, "Legs", LEGS, intensity=1.35, rng=rng))
        runs.append(_make_run(conflict_day + timedelta(days=1), 10, rng))

        # --- Engineered event 2: 4-day overload in the final week ---
        # Four CONSECUTIVE training days + extra runs. Drives flag 2 (consecutive
        # high load) and flag 3 (acute:chronic spike).
        for offset, (title, exercises) in zip(
            range(6, 2, -1), [("Push", PUSH), ("Pull", PULL), ("Legs", LEGS), ("Upper", UPPER)]
        ):
            od = today - timedelta(days=offset)
            workouts = [w for w in workouts if not w["id"].startswith(f"{DEMO_WORKOUT_PREFIX}{od.isoformat()}-")]
            workouts.append(_build_workout(od, title, exercises, intensity=1.5, rng=rng))
            if offset in (6, 4):
                runs.append(_make_run(od, 12, rng))

        # Feed workouts through the real sync pipeline.
        synced, skipped = sync_workouts(_ListSource(workouts))

        # Insert runs (skip any that already exist by hash, mimicking upload dedup).
        existing_hashes = {r.file_hash for r in Run.query.all()}
        added_runs = 0
        for r in runs:
            if r.file_hash in existing_hashes:
                continue
            db.session.add(r)
            existing_hashes.add(r.file_hash)
            added_runs += 1
        db.session.commit()

        # Build daily load + flags exactly as a real sync would.
        recompute_all()

        # Report what we created and which flags fired.
        _report(synced, added_runs)


def _report(synced, added_runs):
    from app.models import DailyLoad
    from app.routes.dashboard import _last_synced  # noqa: F401
    from app.services.flags import compute_all_flags, DayLoadRecord, RunRecord

    loads = DailyLoad.query.all()
    runs = Run.query.all()
    day_records = [
        DayLoadRecord(
            date=r.date,
            lift_tonnage_kg=r.lift_tonnage_kg,
            lift_tonnage_legs=r.lift_tonnage_legs,
            lift_sets_legs=r.lift_sets_legs,
            run_load=r.run_load,
            combined_load=r.combined_load,
        )
        for r in loads
    ]
    run_records = [
        RunRecord(start_time=r.start_time, distance_m=r.distance_m, start_date=r.start_time.date())
        for r in runs
    ]
    flags = compute_all_flags(day_records, run_records)

    print()
    print(f"Workouts synced : {synced}")
    print(f"Runs added      : {added_runs}")
    print(f"Daily-load rows : {len(loads)}")
    print(f"Flags generated : {len(flags)}")
    for f in sorted(flags, key=lambda x: x.date, reverse=True):
        print(f"  [{f.severity}] {f.date}: {f.message}")
    print()
    print("Done. Start the app (python run.py) and grab your screenshots.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Seed demo data for screenshots.")
    p.add_argument("--reset", action="store_true", help="remove previous demo data before seeding")
    p.add_argument("--weeks", type=int, default=14, help="weeks of history to generate (default 14)")
    args = p.parse_args()
    seed(weeks=args.weeks, reset=args.reset)
