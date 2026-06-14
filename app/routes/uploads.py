import hashlib
from datetime import datetime, timedelta
from pathlib import Path

from flask import Blueprint, request, redirect, url_for, flash

from app import db
from app.config import UPLOAD_DIR, ALLOWED_UPLOAD_EXTENSIONS, RUN_DEDUP_WINDOW_S
from app.models import Run, UserSettings
from app.parsers.gpx_parser import parse_gpx, GpxParseError
from app.parsers.fit_parser import parse_fit, FitParseError, FitRejectedError
from app.services.hevy_sync import recompute_all, sync_workouts
from app.services.csv_import import CsvWorkoutSource, CsvImportError

bp = Blueprint("uploads", __name__)


@bp.route("/upload/workouts-csv", methods=["POST"])
def upload_workouts_csv() -> object:
    uploaded_file = request.files.get("file")

    if not uploaded_file or not uploaded_file.filename:
        flash("No file selected.", "error")
        return redirect(url_for("dashboard.index"))

    suffix = Path(uploaded_file.filename).suffix.lower()
    if suffix != ".csv":
        flash(f"Unsupported file type '{suffix}'. Upload a .csv file.", "error")
        return redirect(url_for("dashboard.index"))

    content = uploaded_file.read()
    try:
        source = CsvWorkoutSource(content)
    except CsvImportError as exc:
        flash(f"Could not import CSV: {exc}", "error")
        return redirect(url_for("dashboard.index"))

    synced, skipped = sync_workouts(source)

    if synced > 0:
        settings = UserSettings.query.first()
        recompute_all(settings)

    flash(f"Imported {synced} workout(s) from CSV.", "success")
    if skipped > 0:
        flash(f"{skipped} workout(s) skipped due to unparseable timestamps.", "warning")
    return redirect(url_for("dashboard.index"))


@bp.route("/upload", methods=["POST"])
def upload() -> object:
    uploaded_file = request.files.get("file")

    if not uploaded_file or not uploaded_file.filename:
        flash("No file selected.", "error")
        return redirect(url_for("running.index"))

    filename = uploaded_file.filename
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_UPLOAD_EXTENSIONS:
        flash(f"Unsupported file type '{suffix}'. Upload .gpx or .fit files.", "error")
        return redirect(url_for("running.index"))

    content = uploaded_file.read()
    file_hash = hashlib.sha256(content).hexdigest()

    if Run.query.filter_by(file_hash=file_hash).first():
        flash("This file has already been uploaded.", "info")
        return redirect(url_for("running.index"))

    try:
        if suffix == ".gpx":
            parsed = parse_gpx(content)
        else:
            parsed = parse_fit(content)
    except FitRejectedError as exc:
        flash(f"File rejected: {exc.reason}", "error")
        return redirect(url_for("running.index"))
    except (GpxParseError, FitParseError) as exc:
        flash(f"Could not parse file: {exc}", "error")
        return redirect(url_for("running.index"))

    if _is_duplicate_by_time(parsed.start_time):
        flash("A run with this start time already exists (within 60 seconds).", "info")
        return redirect(url_for("running.index"))

    dest_path = UPLOAD_DIR / f"{file_hash}{suffix}"
    dest_path.write_bytes(content)

    run = Run(
        source_filename=filename,
        file_hash=file_hash,
        start_time=parsed.start_time,
        duration_s=parsed.duration_s,
        distance_m=parsed.distance_m,
        avg_hr=parsed.avg_hr,
        max_hr=parsed.max_hr,
        elevation_gain_m=parsed.elevation_gain_m,
    )
    db.session.add(run)
    db.session.commit()

    settings = UserSettings.query.first()
    recompute_all(settings)

    flash("Run uploaded and processed successfully.", "success")
    return redirect(url_for("running.index"))


def _is_duplicate_by_time(start_time: datetime) -> bool:
    # The file-hash check above catches re-uploads of the same file. This catches
    # the same run exported in two formats (GPX and FIT), which won't byte-match
    # but starts within a few seconds of itself.
    window = timedelta(seconds=RUN_DEDUP_WINDOW_S)
    lower = start_time - window
    upper = start_time + window
    return Run.query.filter(
        Run.start_time >= lower,
        Run.start_time <= upper,
    ).first() is not None
