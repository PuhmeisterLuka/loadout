import os
from pathlib import Path

from flask import Flask
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


def create_app() -> Flask:
    app = Flask(__name__)

    from app.config import (
        DATABASE_URI,
        MAX_UPLOAD_BYTES,
        DATA_DIR,
        UPLOAD_DIR,
        SECRET_KEY_PATH,
    )

    DATA_DIR.mkdir(exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    app.config["SQLALCHEMY_DATABASE_URI"] = DATABASE_URI
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES
    app.config.setdefault("CSRF_ENABLED", True)
    app.secret_key = _load_or_create_secret_key(SECRET_KEY_PATH)

    db.init_app(app)

    with app.app_context():
        from app import models  # noqa: F401  (import so the tables register before create_all)
        db.create_all()
        _enable_wal()
        _migrate_schema()
        _ensure_settings_row()

    from app.security import init_csrf, init_basic_auth
    init_csrf(app)
    init_basic_auth(app)

    from app.routes import dashboard, sync, uploads, settings as settings_routes
    app.register_blueprint(dashboard.bp)
    app.register_blueprint(dashboard.bp_running)
    app.register_blueprint(dashboard.bp_lifting)
    app.register_blueprint(sync.bp)
    app.register_blueprint(uploads.bp)
    app.register_blueprint(settings_routes.bp)

    return app


def _load_or_create_secret_key(path: Path) -> bytes:
    if path.exists():
        return path.read_bytes()
    key = os.urandom(32)
    path.write_bytes(key)
    return key


def _enable_wal() -> None:
    from sqlalchemy import text
    db.session.execute(text("PRAGMA journal_mode=WAL"))
    db.session.commit()


def _migrate_schema() -> None:
    from sqlalchemy import text

    migrations = [
        ("daily_load", "lift_tonnage_legs", "ALTER TABLE daily_load ADD COLUMN lift_tonnage_legs REAL NOT NULL DEFAULT 0.0"),
        ("user_settings", "timezone", "ALTER TABLE user_settings ADD COLUMN timezone TEXT NOT NULL DEFAULT 'Europe/Ljubljana'"),
        ("user_settings", "age", "ALTER TABLE user_settings ADD COLUMN age INTEGER"),
        ("user_settings", "resting_hr", "ALTER TABLE user_settings ADD COLUMN resting_hr INTEGER"),
        ("runs", "load", "ALTER TABLE runs ADD COLUMN load REAL"),
    ]

    for table, column, ddl in migrations:
        try:
            db.session.execute(text(f"SELECT {column} FROM {table} LIMIT 1"))
        except Exception:
            db.session.rollback()
            db.session.execute(text(ddl))
            db.session.commit()


def _ensure_settings_row() -> None:
    from app.models import UserSettings
    if not UserSettings.query.first():
        db.session.add(UserSettings())
        db.session.commit()
