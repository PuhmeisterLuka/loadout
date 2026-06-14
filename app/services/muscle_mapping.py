import json
from app.config import MUSCLE_GROUPS_FILE

_mapping: dict[str, str] | None = None


def _load() -> dict[str, str]:
    global _mapping
    if _mapping is None:
        with open(MUSCLE_GROUPS_FILE, encoding="utf-8") as f:
            _mapping = json.load(f)
    return _mapping


def resolve(exercise_name: str) -> str:
    mapping = _load()
    normalized = exercise_name.strip()
    if normalized in mapping:
        return mapping[normalized]
    _log_unknown(normalized)
    return "other"


def _log_unknown(exercise_name: str) -> None:
    from app.config import UNKNOWN_EXERCISE_LOG_PATH
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    line = f"{now.isoformat()} | {exercise_name}\n"
    with open(UNKNOWN_EXERCISE_LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line)

    _persist_unknown_to_db(exercise_name)


def _persist_unknown_to_db(exercise_name: str) -> None:
    import logging
    try:
        from app import db
        from app.models import UnknownExercise

        existing = UnknownExercise.query.filter_by(exercise_name=exercise_name).first()
        if not existing:
            db.session.add(UnknownExercise(exercise_name=exercise_name))
    except Exception as exc:
        logging.getLogger(__name__).warning("Failed to persist unknown exercise %r: %s", exercise_name, exc)
