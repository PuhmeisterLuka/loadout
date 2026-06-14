from zoneinfo import available_timezones

from flask import Blueprint, render_template, request, redirect, url_for, flash
from cryptography.fernet import Fernet, InvalidToken

from app import db
from app.models import UserSettings
from app.config import (
    FERNET_KEY_PATH,
    AGE_MIN,
    AGE_MAX,
    RESTING_HR_MIN,
    RESTING_HR_MAX,
    MAX_HR_BASE,
    DEFAULT_AGE,
)

bp = Blueprint("settings", __name__)

_TIMEZONES = sorted(available_timezones())


def _get_fernet() -> Fernet:
    if FERNET_KEY_PATH.exists():
        key = FERNET_KEY_PATH.read_bytes()
    else:
        key = Fernet.generate_key()
        FERNET_KEY_PATH.write_bytes(key)
    return Fernet(key)


def encrypt_api_key(plaintext: str) -> str:
    f = _get_fernet()
    return f.encrypt(plaintext.encode()).decode()


def decrypt_api_key(ciphertext: str) -> str | None:
    f = _get_fernet()
    try:
        return f.decrypt(ciphertext.encode()).decode()
    except InvalidToken:
        return None


@bp.route("/settings", methods=["GET", "POST"])
def index() -> object:
    settings = UserSettings.query.first()

    if request.method == "POST":
        if request.form.get("clear_api_key"):
            settings.hevy_api_key_encrypted = None
            db.session.commit()
            flash("API key cleared.", "success")
            return redirect(url_for("settings.index"))

        api_key = request.form.get("api_key", "").strip()
        if api_key:
            settings.hevy_api_key_encrypted = encrypt_api_key(api_key)

        error = _apply_numeric_fields(settings)
        if error:
            flash(error, "error")
            return redirect(url_for("settings.index"))

        tz_changed, error = _apply_timezone(settings)
        if error:
            flash(error, "error")
            return redirect(url_for("settings.index"))

        db.session.commit()

        if tz_changed:
            from app.services.hevy_sync import recompute_all
            recompute_all(settings)
            flash("Timezone changed; daily loads recomputed.", "info")

        flash("Settings saved.", "success")
        return redirect(url_for("settings.index"))

    has_api_key = bool(settings.hevy_api_key_encrypted)
    return render_template(
        "settings.html",
        settings=settings,
        has_api_key=has_api_key,
        timezones=_TIMEZONES,
        default_max_hr=MAX_HR_BASE - (settings.age or DEFAULT_AGE),
    )


def _apply_numeric_fields(settings: UserSettings) -> str | None:
    bodyweight_str = request.form.get("bodyweight_kg", "").strip()
    if bodyweight_str:
        try:
            settings.bodyweight_kg = float(bodyweight_str)
        except ValueError:
            return "Invalid bodyweight value."
    elif "bodyweight_kg" in request.form:
        settings.bodyweight_kg = None

    max_hr_str = request.form.get("max_hr_override", "").strip()
    if max_hr_str:
        try:
            settings.max_hr_override = int(max_hr_str)
        except ValueError:
            return "Invalid max HR value."
    elif "max_hr_override" in request.form:
        settings.max_hr_override = None

    age_str = request.form.get("age", "").strip()
    if age_str:
        try:
            age = int(age_str)
        except ValueError:
            return "Invalid age value."
        if not (AGE_MIN <= age <= AGE_MAX):
            return f"Age must be between {AGE_MIN} and {AGE_MAX}."
        settings.age = age
    elif "age" in request.form:
        settings.age = None

    resting_hr_str = request.form.get("resting_hr", "").strip()
    if resting_hr_str:
        try:
            resting_hr = int(resting_hr_str)
        except ValueError:
            return "Invalid resting HR value."
        if not (RESTING_HR_MIN <= resting_hr <= RESTING_HR_MAX):
            return f"Resting HR must be between {RESTING_HR_MIN} and {RESTING_HR_MAX}."
        settings.resting_hr = resting_hr
    elif "resting_hr" in request.form:
        settings.resting_hr = None

    return None


def _apply_timezone(settings: UserSettings) -> tuple[bool, str | None]:
    timezone_str = request.form.get("timezone", "").strip()
    if not timezone_str:
        return False, None
    if timezone_str not in _TIMEZONES:
        return False, "Unknown timezone."
    changed = timezone_str != settings.timezone
    settings.timezone = timezone_str
    return changed, None
