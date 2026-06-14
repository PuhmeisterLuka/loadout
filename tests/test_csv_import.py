import pytest

from app.services.csv_import import CsvWorkoutSource, CsvImportError


HEADER = "workout_id,title,start_time,end_time,exercise,weight_kg,reps,rpe,set_type\n"


def source_from(rows: str) -> CsvWorkoutSource:
    return CsvWorkoutSource((HEADER + rows).encode("utf-8"))


class TestCsvValidation:
    def test_missing_columns_raises(self):
        with pytest.raises(CsvImportError):
            CsvWorkoutSource(b"foo,bar\n1,2\n")

    def test_empty_file_raises(self):
        with pytest.raises(CsvImportError):
            CsvWorkoutSource(b"")

    def test_non_utf8_raises(self):
        with pytest.raises(CsvImportError):
            CsvWorkoutSource(b"\xff\xfe\x00bad")


class TestCsvGrouping:
    def test_rows_grouped_into_one_workout(self):
        rows = (
            "1,Push,2026-01-01T10:00:00Z,2026-01-01T11:00:00Z,Bench Press,60,10,8,normal\n"
            "1,Push,2026-01-01T10:00:00Z,2026-01-01T11:00:00Z,Bench Press,60,8,9,normal\n"
        )
        workouts = list(source_from(rows).fetch_all_workouts())
        assert len(workouts) == 1
        w = workouts[0]
        assert w["id"] == "csv-1"
        assert w["title"] == "Push"
        assert len(w["exercises"]) == 1
        assert len(w["exercises"][0]["sets"]) == 2

    def test_distinct_workout_ids_split(self):
        rows = (
            "1,A,2026-01-01T10:00:00Z,2026-01-01T11:00:00Z,Squat,100,5,,normal\n"
            "2,B,2026-01-02T10:00:00Z,2026-01-02T11:00:00Z,Deadlift,140,5,,normal\n"
        )
        workouts = list(source_from(rows).fetch_all_workouts())
        assert {w["id"] for w in workouts} == {"csv-1", "csv-2"}

    def test_multiple_exercises_within_workout(self):
        rows = (
            "1,Day,2026-01-01T10:00:00Z,2026-01-01T11:00:00Z,Squat,100,5,,normal\n"
            "1,Day,2026-01-01T10:00:00Z,2026-01-01T11:00:00Z,Leg Press,200,10,,normal\n"
        )
        w = list(source_from(rows).fetch_all_workouts())[0]
        names = {e["title"] for e in w["exercises"]}
        assert names == {"Squat", "Leg Press"}

    def test_bad_numeric_set_skipped(self):
        rows = (
            "1,Day,2026-01-01T10:00:00Z,2026-01-01T11:00:00Z,Squat,heavy,5,,normal\n"
            "1,Day,2026-01-01T10:00:00Z,2026-01-01T11:00:00Z,Squat,100,5,,normal\n"
        )
        w = list(source_from(rows).fetch_all_workouts())[0]
        assert len(w["exercises"][0]["sets"]) == 1

    def test_rpe_parsed_when_present(self):
        rows = "1,Day,2026-01-01T10:00:00Z,2026-01-01T11:00:00Z,Squat,100,5,7.5,normal\n"
        w = list(source_from(rows).fetch_all_workouts())[0]
        assert w["exercises"][0]["sets"][0]["rpe"] == 7.5
