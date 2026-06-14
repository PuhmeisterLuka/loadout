import csv
import io
import math
from datetime import date, datetime, timedelta, timezone

from flask import Blueprint, Response, current_app, render_template, request, flash

from app import db
from app.models import DailyLoad, Workout, Run, ExerciseSet, UserSettings
from app.services.flags import (
    compute_all_flags,
    DayLoadRecord,
    RunRecord,
)
from app.config import (
    CHART_WEEKS,
    STALE_SYNC_HOURS,
    RUNS_PER_PAGE,
    LIFTING_HISTORY_WEEKS,
    EXERCISE_RECENT_SETS_LIMIT,
)

bp = Blueprint("dashboard", __name__)


@bp.route("/")
def index() -> object:
    settings = UserSettings.query.first()
    _maybe_auto_sync(settings)
    last_synced = _last_synced()

    chart_days = CHART_WEEKS * 7
    cutoff = date.today() - timedelta(days=chart_days)

    load_records = (
        DailyLoad.query
        .filter(DailyLoad.date >= cutoff)
        .order_by(DailyLoad.date)
        .all()
    )

    chart_data = [
        {
            "date": str(r.date),
            "lift": round(r.lift_tonnage_kg, 1),
            "run": round(r.run_load, 2),
            "combined": round(r.combined_load, 2),
        }
        for r in load_records
    ]

    all_load = DailyLoad.query.all()
    all_runs = Run.query.all()

    day_records = [
        DayLoadRecord(
            date=r.date,
            lift_tonnage_kg=r.lift_tonnage_kg,
            lift_tonnage_legs=r.lift_tonnage_legs,
            lift_sets_legs=r.lift_sets_legs,
            run_load=r.run_load,
            combined_load=r.combined_load,
        )
        for r in all_load
    ]

    run_records = [
        RunRecord(
            start_time=r.start_time,
            distance_m=r.distance_m,
            start_date=r.start_time.date(),
        )
        for r in all_runs
    ]

    # Compute flags over the full history (the trailing averages need it) but
    # only show ones inside the chart window, so every flag has a visible bar.
    flags = compute_all_flags(day_records, run_records)
    flags = [f for f in flags if f.date >= cutoff]
    flags_sorted = sorted(flags, key=lambda f: f.date, reverse=True)

    return render_template(
        "dashboard.html",
        chart_data=chart_data,
        flags=flags_sorted,
        last_synced=last_synced,
        total_workouts=Workout.query.count(),
        total_runs=Run.query.count(),
        has_api_key=bool(settings and settings.hevy_api_key_encrypted),
    )


@bp.route("/export/daily-load.csv")
def export_daily_load() -> object:
    rows = DailyLoad.query.order_by(DailyLoad.date).all()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([
        "date",
        "lift_tonnage_kg",
        "lift_tonnage_legs",
        "lift_sets_total",
        "lift_sets_legs",
        "run_load",
        "combined_load",
    ])
    for r in rows:
        writer.writerow([
            r.date.isoformat(),
            round(r.lift_tonnage_kg, 2),
            round(r.lift_tonnage_legs, 2),
            r.lift_sets_total,
            r.lift_sets_legs,
            round(r.run_load, 2),
            round(r.combined_load, 2),
        ])
    return Response(
        buffer.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=daily_load.csv"},
    )


def _maybe_auto_sync(settings: UserSettings | None) -> None:
    if current_app.config.get("TESTING"):
        return
    if not settings or not settings.hevy_api_key_encrypted:
        return
    if not _sync_is_stale(_last_synced()):
        return

    from app.routes.settings import decrypt_api_key
    from app.services.hevy_sync import sync_from_api

    api_key = decrypt_api_key(settings.hevy_api_key_encrypted)
    if not api_key:
        return

    synced, skipped, error = sync_from_api(api_key)
    if error:
        flash(f"Auto-sync failed: {error}", "warning")
    elif synced > 0:
        flash(f"Auto-synced {synced} workout(s).", "info")


def _sync_is_stale(last_synced: datetime | None) -> bool:
    if last_synced is None:
        return True
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return now - last_synced > timedelta(hours=STALE_SYNC_HOURS)


def _last_synced() -> object:
    return db.session.query(db.func.max(Workout.synced_at)).scalar()


bp_running = Blueprint("running", __name__)


@bp_running.route("/running")
def index() -> object:
    total_runs = Run.query.count()
    pages = max(1, math.ceil(total_runs / RUNS_PER_PAGE))
    page = request.args.get("page", 1, type=int) or 1
    page = min(max(page, 1), pages)

    runs_page = (
        Run.query
        .order_by(Run.start_time.desc())
        .limit(RUNS_PER_PAGE)
        .offset((page - 1) * RUNS_PER_PAGE)
        .all()
    )

    run_rows = []
    for r in runs_page:
        pace_str = _format_pace(r.duration_s, r.distance_m)
        run_rows.append({
            "id": r.id,
            "date": r.start_time.date(),
            "distance_km": round(r.distance_m / 1000, 2),
            "duration_str": _format_duration(r.duration_s),
            "pace": pace_str,
            "avg_hr": round(r.avg_hr) if r.avg_hr else None,
            "load": round(r.load, 1) if r.load is not None else None,
        })

    all_runs = Run.query.order_by(Run.start_time).all()
    weekly = _weekly_distance(all_runs, CHART_WEEKS)

    return render_template(
        "running.html",
        run_rows=run_rows,
        weekly_chart=weekly,
        page=page,
        pages=pages,
    )


def _weekly_distance(runs: list, weeks: int) -> list[dict]:
    today = date.today()
    result = []
    for w in range(weeks - 1, -1, -1):
        week_end = today - timedelta(days=w * 7)
        week_start = week_end - timedelta(days=6)
        total_km = sum(
            r.distance_m / 1000
            for r in runs
            if week_start <= r.start_time.date() <= week_end
        )
        result.append({"week": str(week_start), "distance_km": round(total_km, 2)})
    return result


def _format_pace(duration_s: float, distance_m: float) -> str:
    if distance_m <= 0:
        return "—"
    pace_s_per_km = (duration_s / distance_m) * 1000
    minutes = int(pace_s_per_km // 60)
    seconds = int(pace_s_per_km % 60)
    return f"{minutes}:{seconds:02d}/km"


def _format_duration(duration_s: float) -> str:
    total = int(duration_s)
    hours = total // 3600
    minutes = (total % 3600) // 60
    seconds = total % 60
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


bp_lifting = Blueprint("lifting", __name__)


@bp_lifting.route("/lifting")
def index() -> object:
    from collections import defaultdict

    weeks = LIFTING_HISTORY_WEEKS
    today = date.today()
    cutoff = today - timedelta(days=weeks * 7)

    sets = (
        ExerciseSet.query
        .join(Workout)
        .filter(Workout.start_time >= cutoff)
        .all()
    )

    muscle_week_sets: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    week_labels: list[str] = []

    for w in range(weeks - 1, -1, -1):
        week_end = today - timedelta(days=w * 7)
        week_start = week_end - timedelta(days=6)
        label = str(week_start)
        if label not in week_labels:
            week_labels.append(label)

        for s in sets:
            wd = s.workout.start_time.date()
            if week_start <= wd <= week_end:
                muscle_week_sets[s.muscle_group][label] += 1

    load_records = (
        DailyLoad.query
        .filter(DailyLoad.date >= cutoff)
        .order_by(DailyLoad.date)
        .all()
    )
    tonnage_chart = [
        {"date": str(r.date), "tonnage": round(r.lift_tonnage_kg, 1)}
        for r in load_records
    ]

    muscles = sorted(muscle_week_sets.keys())
    table_rows = [
        {"muscle": m, "weeks": [muscle_week_sets[m].get(w, 0) for w in week_labels]}
        for m in muscles
    ]

    settings = UserSettings.query.first()
    week_tonnage = sum(
        r.lift_tonnage_kg for r in load_records
        if r.date >= today - timedelta(days=6)
    )
    relative_tonnage = None
    if settings and settings.bodyweight_kg and settings.bodyweight_kg > 0:
        relative_tonnage = round(week_tonnage / settings.bodyweight_kg, 1)

    exercise_names = sorted(
        name for (name,) in db.session.query(ExerciseSet.exercise_name).distinct()
    )
    exercise_query = request.args.get("exercise", "").strip()
    drilldown = _exercise_drilldown(exercise_query, weeks, today) if exercise_query else None

    return render_template(
        "lifting.html",
        week_labels=week_labels,
        table_rows=table_rows,
        tonnage_chart=tonnage_chart,
        week_tonnage=round(week_tonnage, 1),
        relative_tonnage=relative_tonnage,
        exercise_names=exercise_names,
        exercise_query=exercise_query,
        drilldown=drilldown,
    )


def _exercise_drilldown(exercise_name: str, weeks: int, today: date) -> dict | None:
    ex_sets = (
        ExerciseSet.query
        .join(Workout)
        .filter(ExerciseSet.exercise_name == exercise_name)
        .order_by(Workout.start_time.desc())
        .all()
    )
    if not ex_sets:
        return None

    week_labels: list[str] = []
    weekly_sets: list[int] = []
    weekly_tonnage: list[float] = []
    for w in range(weeks - 1, -1, -1):
        week_end = today - timedelta(days=w * 7)
        week_start = week_end - timedelta(days=6)
        in_week = [
            s for s in ex_sets
            if week_start <= s.workout.start_time.date() <= week_end
        ]
        week_labels.append(str(week_start))
        weekly_sets.append(len(in_week))
        weekly_tonnage.append(round(sum(s.weight_kg * s.reps for s in in_week), 1))

    recent = [
        {
            "date": str(s.workout.start_time.date()),
            "weight_kg": s.weight_kg,
            "reps": s.reps,
            "rpe": s.rpe,
        }
        for s in ex_sets[:EXERCISE_RECENT_SETS_LIMIT]
    ]

    return {
        "name": exercise_name,
        "week_labels": week_labels,
        "weekly_sets": weekly_sets,
        "weekly_tonnage": weekly_tonnage,
        "recent": recent,
        "total_sets": len(ex_sets),
    }
