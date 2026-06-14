from flask import Blueprint, redirect, url_for, flash

from app.models import UserSettings
from app.routes.settings import decrypt_api_key
from app.services.hevy_sync import sync_from_api

bp = Blueprint("sync", __name__)


@bp.route("/sync", methods=["POST"])
def trigger() -> object:
    settings = UserSettings.query.first()

    if not settings.hevy_api_key_encrypted:
        flash("No Hevy API key configured. Please add one in Settings.", "error")
        return redirect(url_for("dashboard.index"))

    api_key = decrypt_api_key(settings.hevy_api_key_encrypted)
    if not api_key:
        flash("Could not decrypt the Hevy API key. Please re-enter it in Settings.", "error")
        return redirect(url_for("dashboard.index"))

    count, skipped, error = sync_from_api(api_key)

    if error:
        flash(f"Sync failed: {error}", "error")
    else:
        flash(f"Synced {count} workout(s) successfully.", "success")
        if skipped > 0:
            flash(f"{skipped} workout(s) skipped due to unparseable timestamps.", "warning")

    return redirect(url_for("dashboard.index"))
