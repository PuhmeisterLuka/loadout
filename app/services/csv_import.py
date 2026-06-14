import csv
import io
from typing import Iterator

from app.services.hevy_client import WorkoutSource
from app.config import CSV_IMPORT_REQUIRED_COLUMNS


class CsvImportError(Exception):
    pass


class CsvWorkoutSource(WorkoutSource):
    def __init__(self, content: bytes) -> None:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise CsvImportError("File is not valid UTF-8.") from exc

        reader = csv.DictReader(io.StringIO(text))
        if reader.fieldnames is None:
            raise CsvImportError("CSV file is empty.")

        missing = [c for c in CSV_IMPORT_REQUIRED_COLUMNS if c not in reader.fieldnames]
        if missing:
            raise CsvImportError(f"Missing required columns: {', '.join(missing)}.")

        self._rows = list(reader)

    def fetch_all_workouts(self) -> Iterator[dict]:
        grouped: dict[str, dict] = {}
        order: list[str] = []

        for row in self._rows:
            workout_id = (row.get("workout_id") or "").strip()
            if not workout_id:
                continue

            if workout_id not in grouped:
                title = (row.get("title") or "").strip() or "Imported workout"
                grouped[workout_id] = {
                    "id": f"csv-{workout_id}",
                    "title": title,
                    "start_time": (row.get("start_time") or "").strip(),
                    "end_time": (row.get("end_time") or "").strip(),
                    "exercises": [],
                }
                order.append(workout_id)

            exercise_name = (row.get("exercise") or "").strip()
            set_entry = _parse_set(row)
            if exercise_name and set_entry is not None:
                _append_set(grouped[workout_id]["exercises"], exercise_name, set_entry)

        for workout_id in order:
            yield grouped[workout_id]


def _parse_set(row: dict) -> dict | None:
    try:
        weight_kg = float(row.get("weight_kg") or "")
        reps = int(row.get("reps") or "")
    except ValueError:
        return None

    entry: dict = {"weight_kg": weight_kg, "reps": reps}

    rpe_raw = (row.get("rpe") or "").strip()
    if rpe_raw:
        try:
            entry["rpe"] = float(rpe_raw)
        except ValueError:
            pass

    set_type = (row.get("set_type") or "").strip()
    if set_type:
        entry["set_type"] = set_type

    return entry


def _append_set(exercises: list, name: str, set_entry: dict) -> None:
    for exercise in exercises:
        if exercise["title"] == name:
            exercise["sets"].append(set_entry)
            return
    exercises.append({"title": name, "sets": [set_entry]})
