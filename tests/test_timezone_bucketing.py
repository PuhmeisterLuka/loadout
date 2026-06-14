from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.services.hevy_sync import _local_date, _user_tz, _hr_params


class FakeSettings:
    def __init__(self, timezone=None, age=None, resting_hr=None, max_hr_override=None):
        self.timezone = timezone
        self.age = age
        self.resting_hr = resting_hr
        self.max_hr_override = max_hr_override


class TestLocalDate:
    def test_late_utc_rolls_to_next_local_day(self):
        # 23:50 UTC on Jan 1 is 00:50 Jan 2 in UTC+1
        dt = datetime(2026, 1, 1, 23, 50, 0)
        tz = ZoneInfo("Europe/Ljubljana")
        assert _local_date(dt, tz) == date(2026, 1, 2)

    def test_utc_tz_keeps_same_day(self):
        dt = datetime(2026, 1, 1, 23, 50, 0)
        assert _local_date(dt, ZoneInfo("UTC")) == date(2026, 1, 1)


class TestUserTz:
    def test_valid_timezone(self):
        assert _user_tz(FakeSettings(timezone="America/New_York")).key == "America/New_York"

    def test_missing_falls_back_to_default(self):
        assert _user_tz(FakeSettings(timezone=None)).key == "Europe/Ljubljana"

    def test_invalid_falls_back_to_default(self):
        assert _user_tz(FakeSettings(timezone="Not/AZone")).key == "Europe/Ljubljana"


class TestHrParams:
    def test_defaults(self):
        resting, max_hr = _hr_params(FakeSettings())
        assert resting == 60
        assert max_hr == 197

    def test_age_drives_max_hr(self):
        _, max_hr = _hr_params(FakeSettings(age=40))
        assert max_hr == 180

    def test_override_wins_over_age(self):
        _, max_hr = _hr_params(FakeSettings(age=40, max_hr_override=190))
        assert max_hr == 190

    def test_custom_resting_hr(self):
        resting, _ = _hr_params(FakeSettings(resting_hr=48))
        assert resting == 48
