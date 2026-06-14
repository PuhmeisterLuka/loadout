import io
from dataclasses import dataclass
from datetime import datetime

from fitparse import FitFile, FitParseError as _FitParseError

from app.config import ALLOWED_FIT_SPORTS


@dataclass
class ParsedRun:
    start_time: datetime
    duration_s: float
    distance_m: float
    avg_hr: float | None
    max_hr: float | None
    elevation_gain_m: float | None


class FitParseError(Exception):
    pass


class FitRejectedError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def parse_fit(content: bytes) -> ParsedRun:
    try:
        fit = FitFile(io.BytesIO(content))
        messages = list(fit.get_messages())
    except _FitParseError as exc:
        raise FitParseError(f"Failed to parse FIT file: {exc}") from exc

    _validate_sport(messages)

    session = _find_session(messages)
    if session is None:
        raise FitParseError("FIT file contains no session message")

    start_time = _get_field(session, "start_time")
    if not isinstance(start_time, datetime):
        raise FitParseError("FIT session has no valid start_time")

    total_elapsed = _get_field(session, "total_elapsed_time") or 0.0
    total_timer = _get_field(session, "total_timer_time") or 0.0
    duration_s = float(total_timer if total_timer > 0 else total_elapsed)

    distance_raw = _get_field(session, "total_distance")
    distance_m = float(distance_raw) if isinstance(distance_raw, (int, float)) else 0.0

    avg_hr_raw = _get_field(session, "avg_heart_rate")
    avg_hr = float(avg_hr_raw) if isinstance(avg_hr_raw, (int, float)) and avg_hr_raw > 0 else None

    max_hr_raw = _get_field(session, "max_heart_rate")
    max_hr = float(max_hr_raw) if isinstance(max_hr_raw, (int, float)) and max_hr_raw > 0 else None

    gain_raw = _get_field(session, "total_ascent")
    elevation_gain_m = float(gain_raw) if isinstance(gain_raw, (int, float)) else None

    if hasattr(start_time, "tzinfo") and start_time.tzinfo is not None:
        start_time = start_time.replace(tzinfo=None)

    return ParsedRun(
        start_time=start_time,
        duration_s=duration_s,
        distance_m=distance_m,
        avg_hr=avg_hr,
        max_hr=max_hr,
        elevation_gain_m=elevation_gain_m,
    )


def _validate_sport(messages: list) -> None:
    for msg in messages:
        if msg.name == "sport":
            sport_raw = _get_field(msg, "sport")
            if sport_raw is None:
                continue
            sport = str(sport_raw).lower()
            if sport not in ALLOWED_FIT_SPORTS:
                raise FitRejectedError(f"Activity sport '{sport}' is not a run")
            return
    for msg in messages:
        if msg.name == "session":
            sport_raw = _get_field(msg, "sport")
            if sport_raw is None:
                continue
            sport = str(sport_raw).lower()
            if sport not in ALLOWED_FIT_SPORTS:
                raise FitRejectedError(f"Activity sport '{sport}' is not a run")
            return


def _find_session(messages: list) -> object | None:
    for msg in messages:
        if msg.name == "session":
            return msg
    return None


def _get_field(message: object, field_name: str) -> object | None:
    try:
        return message.get_value(field_name)
    except KeyError:
        return None
