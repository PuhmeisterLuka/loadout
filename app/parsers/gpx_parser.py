from dataclasses import dataclass
from datetime import datetime

import gpxpy
import gpxpy.gpx


@dataclass
class ParsedRun:
    start_time: datetime
    duration_s: float
    distance_m: float
    avg_hr: float | None
    max_hr: float | None
    elevation_gain_m: float | None


class GpxParseError(Exception):
    pass


def parse_gpx(content: bytes) -> ParsedRun:
    try:
        gpx = gpxpy.parse(content.decode("utf-8", errors="replace"))
    except Exception as exc:
        raise GpxParseError(f"Failed to parse GPX: {exc}") from exc

    if not gpx.tracks:
        raise GpxParseError("GPX file contains no tracks")

    start_time = gpx.get_time_bounds().start_time
    if start_time is None:
        raise GpxParseError("GPX file has no time data")

    moving_data = gpx.get_moving_data()
    duration_s = moving_data.moving_time if moving_data else 0.0
    if duration_s <= 0:
        time_bounds = gpx.get_time_bounds()
        if time_bounds.start_time and time_bounds.end_time:
            delta = time_bounds.end_time - time_bounds.start_time
            duration_s = delta.total_seconds()

    distance_m = gpx.length_2d() or 0.0

    uphill, _ = gpx.get_uphill_downhill()
    elevation_gain_m = float(uphill) if uphill is not None else None

    hr_values = _extract_hr_values(gpx)
    avg_hr = sum(hr_values) / len(hr_values) if hr_values else None
    max_hr = float(max(hr_values)) if hr_values else None

    if start_time.tzinfo is not None:
        start_time = start_time.replace(tzinfo=None)

    return ParsedRun(
        start_time=start_time,
        duration_s=float(duration_s),
        distance_m=float(distance_m),
        avg_hr=round(avg_hr, 1) if avg_hr is not None else None,
        max_hr=max_hr,
        elevation_gain_m=elevation_gain_m,
    )


def _extract_hr_values(gpx: gpxpy.gpx.GPX) -> list[float]:
    values: list[float] = []
    for track in gpx.tracks:
        for segment in track.segments:
            for point in segment.points:
                if point.extensions:
                    hr = _find_hr_in_extensions(point.extensions)
                    if hr is not None:
                        values.append(hr)
    return values


def _find_hr_in_extensions(extensions: list) -> float | None:
    for ext in extensions:
        if hasattr(ext, "tag") and "hr" in ext.tag.lower():
            try:
                return float(ext.text)
            except (TypeError, ValueError):
                pass
        if hasattr(ext, "__iter__"):
            result = _find_hr_in_extensions(list(ext))
            if result is not None:
                return result
    return None
