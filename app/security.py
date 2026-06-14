import hmac
import os
import secrets

from flask import Response, abort, request, session


def csrf_token() -> str:
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_hex(32)
    return session["_csrf_token"]


def init_csrf(app) -> None:
    @app.before_request
    def _verify_csrf():
        if request.method != "POST":
            return
        if not app.config.get("CSRF_ENABLED", True):
            return
        expected = session.get("_csrf_token")
        provided = request.form.get("_csrf_token", "")
        if not expected or not hmac.compare_digest(expected, provided):
            abort(400, description="CSRF token missing or invalid.")

    @app.context_processor
    def _inject_csrf():
        return {"csrf_token": csrf_token}


def init_basic_auth(app) -> None:
    username = os.environ.get("LOADOUT_USERNAME")
    password = os.environ.get("LOADOUT_PASSWORD")
    if not username or not password:
        return

    @app.before_request
    def _require_auth():
        auth = request.authorization
        if auth is not None and auth.type == "basic":
            user_ok = hmac.compare_digest(auth.username or "", username)
            pass_ok = hmac.compare_digest(auth.password or "", password)
            if user_ok and pass_ok:
                return
        return Response(
            "Authentication required.",
            401,
            {"WWW-Authenticate": 'Basic realm="Loadout"'},
        )
