from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from app.services.hevy_sync import _parse_dt, sync_workouts, _user_tz


class TestParseDt:
    def test_utc_z_suffix(self):
        result = _parse_dt("2026-06-01T10:00:00Z")
        assert result == datetime(2026, 6, 1, 10, 0, 0)
        assert result.tzinfo is None

    def test_offset_plus_one_converts_to_utc(self):
        result = _parse_dt("2026-06-01T10:00:00+01:00")
        assert result == datetime(2026, 6, 1, 9, 0, 0)
        assert result.tzinfo is None

    def test_offset_minus_five_converts_to_utc(self):
        result = _parse_dt("2026-06-01T10:00:00-05:00")
        assert result == datetime(2026, 6, 1, 15, 0, 0)
        assert result.tzinfo is None

    def test_naive_iso_preserved(self):
        result = _parse_dt("2026-06-01T10:00:00")
        assert result == datetime(2026, 6, 1, 10, 0, 0)
        assert result.tzinfo is None

    def test_garbage_returns_none(self):
        assert _parse_dt("not-a-date") is None

    def test_empty_string_returns_none(self):
        assert _parse_dt("") is None

    def test_none_returns_none(self):
        assert _parse_dt(None) is None

    def test_integer_returns_none(self):
        assert _parse_dt(12345) is None


class TestSyncWorkoutsSkipCount:
    def test_garbage_timestamp_counted_as_skipped(self, client):
        class MockSource:
            def fetch_all_workouts(self):
                yield {"id": "bad1", "title": "x", "start_time": "garbage", "end_time": "2026-06-01T11:00:00Z", "exercises": []}

        from app import db as _db

        with client.application.app_context():
            synced, skipped = sync_workouts(MockSource())
            _db.session.rollback()

        assert synced == 0
        assert skipped == 1

    def test_valid_workout_counted_as_synced(self, client):
        class MockSource:
            def fetch_all_workouts(self):
                yield {"id": "sync_test_1", "title": "Valid", "start_time": "2026-01-01T10:00:00Z", "end_time": "2026-01-01T11:00:00Z", "exercises": []}

        from app import db as _db

        with client.application.app_context():
            synced, skipped = sync_workouts(MockSource())
            _db.session.rollback()

        assert synced == 1
        assert skipped == 0

    def test_mixed_batch_counts_both(self, client):
        class MockSource:
            def fetch_all_workouts(self):
                yield {"id": "mix_good", "title": "Good", "start_time": "2026-02-01T10:00:00Z", "end_time": "2026-02-01T11:00:00Z", "exercises": []}
                yield {"id": "mix_bad", "title": "Bad", "start_time": "nope", "end_time": "2026-02-01T11:00:00Z", "exercises": []}

        from app import db as _db

        with client.application.app_context():
            synced, skipped = sync_workouts(MockSource())
            _db.session.rollback()

        assert synced == 1
        assert skipped == 1


class TestUserTzFallback:
    def test_unknown_timezone_falls_back_to_default(self):
        class S:
            timezone = "Not/AZone"

        assert str(_user_tz(S())) == "Europe/Ljubljana"

    def test_missing_tz_database_degrades_to_utc(self, monkeypatch):
        from datetime import timezone
        import app.services.hevy_sync as sync

        def boom(name):
            raise KeyError(name)

        monkeypatch.setattr(sync, "ZoneInfo", boom)
        assert sync._user_tz(None) is timezone.utc


def _make_response(data: dict) -> MagicMock:
    m = MagicMock()
    m.ok = True
    m.status_code = 200
    m.json.return_value = data
    return m


class TestHevyClientPagination:
    def test_fetches_all_pages(self):
        from app.services.hevy_client import HevyClient

        page1 = {"page_count": 2, "workouts": [{"id": "w1"}]}
        page2 = {"page_count": 2, "workouts": [{"id": "w2"}]}

        with patch("requests.Session.get", side_effect=[_make_response(page1), _make_response(page2)]):
            results = list(HevyClient("key").fetch_all_workouts())

        assert [r["id"] for r in results] == ["w1", "w2"]

    def test_all_workouts_returned_regardless_of_age(self):
        from app.services.hevy_client import HevyClient

        page = {
            "page_count": 1,
            "workouts": [
                {"id": "recent", "updated_at": "2026-06-10T10:00:00Z"},
                {"id": "old",    "updated_at": "2024-01-01T10:00:00Z"},
            ],
        }

        with patch("requests.Session.get", return_value=_make_response(page)):
            results = list(HevyClient("key").fetch_all_workouts())

        assert len(results) == 2
        assert any(r["id"] == "old" for r in results)

    def test_single_page_stops_after_last_page(self):
        from app.services.hevy_client import HevyClient

        page = {"page_count": 1, "workouts": [{"id": "only"}]}

        with patch("requests.Session.get", return_value=_make_response(page)) as mock_get:
            results = list(HevyClient("key").fetch_all_workouts())

        assert mock_get.call_count == 1
        assert len(results) == 1
