import pytest


class TestDashboardRoute:
    def test_dashboard_returns_200(self, client):
        response = client.get("/")
        assert response.status_code == 200

    def test_dashboard_contains_heading(self, client):
        response = client.get("/")
        assert b"Dashboard" in response.data


class TestLiftingRoute:
    def test_lifting_returns_200(self, client):
        response = client.get("/lifting")
        assert response.status_code == 200


class TestRunningRoute:
    def test_running_returns_200(self, client):
        response = client.get("/running")
        assert response.status_code == 200


class TestSettingsRoute:
    def test_settings_get_returns_200(self, client):
        response = client.get("/settings")
        assert response.status_code == 200

    def test_settings_post_redirects(self, client):
        response = client.post("/settings", data={"bodyweight_kg": "80"})
        assert response.status_code == 302

    def test_settings_post_invalid_bodyweight(self, client):
        response = client.post("/settings", data={"bodyweight_kg": "notanumber"}, follow_redirects=True)
        assert b"Invalid" in response.data


class TestSyncRoute:
    def test_sync_without_api_key_redirects(self, client):
        response = client.post("/sync", follow_redirects=True)
        assert b"API key" in response.data


class TestUploadRoute:
    def test_upload_no_file_redirects(self, client):
        response = client.post("/upload", data={}, content_type="multipart/form-data", follow_redirects=True)
        assert response.status_code == 200

    def test_upload_wrong_extension(self, client):
        from io import BytesIO
        data = {"file": (BytesIO(b"fake content"), "workout.csv")}
        response = client.post(
            "/upload",
            data=data,
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        assert b"Unsupported" in response.data


class TestExportRoute:
    def test_export_returns_csv(self, client):
        response = client.get("/export/daily-load.csv")
        assert response.status_code == 200
        assert response.mimetype == "text/csv"
        assert b"date,lift_tonnage_kg" in response.data


class TestWorkoutsCsvImport:
    def test_wrong_extension_rejected(self, client):
        from io import BytesIO
        data = {"file": (BytesIO(b"x"), "workout.txt")}
        response = client.post(
            "/upload/workouts-csv",
            data=data,
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        assert b"Unsupported" in response.data

    def test_valid_csv_imported(self, client):
        from io import BytesIO
        csv = (
            b"workout_id,title,start_time,end_time,exercise,weight_kg,reps\n"
            b"99,Imported,2026-03-01T10:00:00Z,2026-03-01T11:00:00Z,Bench,60,10\n"
        )
        data = {"file": (BytesIO(csv), "workouts.csv")}
        response = client.post(
            "/upload/workouts-csv",
            data=data,
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        assert b"Imported 1 workout" in response.data


class TestRunningPagination:
    def test_page_param_accepted(self, client):
        response = client.get("/running?page=1")
        assert response.status_code == 200

    def test_out_of_range_page_clamped(self, client):
        response = client.get("/running?page=999")
        assert response.status_code == 200


class TestExerciseDrilldown:
    def test_unknown_exercise_shows_empty_state(self, client):
        response = client.get("/lifting?exercise=DoesNotExist")
        assert response.status_code == 200
        assert b"No sets found" in response.data


class TestSettingsExtras:
    def test_invalid_age_rejected(self, client):
        response = client.post("/settings", data={"age": "5"}, follow_redirects=True)
        assert b"Age must be between" in response.data

    def test_invalid_timezone_rejected(self, client):
        response = client.post("/settings", data={"timezone": "Not/AZone"}, follow_redirects=True)
        assert b"Unknown timezone" in response.data

    def test_valid_settings_saved(self, client):
        response = client.post(
            "/settings",
            data={"age": "30", "resting_hr": "50", "timezone": "UTC"},
            follow_redirects=True,
        )
        assert b"Settings saved" in response.data


class TestFlagWindowing:
    def test_flag_older_than_chart_window_is_hidden(self, client):
        # A leg/run conflict more than 12 weeks back should not show on the
        # dashboard, since the chart only goes back that far and a flag with
        # no matching bar is confusing.
        from datetime import date, datetime, timedelta
        from app import db as _db
        from app.models import DailyLoad, Run

        today = date.today()
        old = today - timedelta(days=200)
        days = [old - timedelta(days=2), old - timedelta(days=1), old]
        with client.application.app_context():
            _db.session.add_all([
                DailyLoad(date=days[0], lift_tonnage_legs=1000.0, lift_sets_legs=5),
                DailyLoad(date=days[1], lift_tonnage_legs=1000.0, lift_sets_legs=5),
                DailyLoad(date=days[2], lift_tonnage_legs=20000.0, lift_sets_legs=8),
            ])
            run = Run(
                source_filename="windowtest.gpx",
                file_hash="windowtest-hash",
                start_time=datetime(old.year, old.month, old.day, 9, 0, 0),
                duration_s=3600.0,
                distance_m=10000.0,
            )
            _db.session.add(run)
            _db.session.commit()

            try:
                response = client.get("/")
                assert response.status_code == 200
                assert str(days[2]).encode() not in response.data
            finally:
                for d in days:
                    DailyLoad.query.filter_by(date=d).delete()
                Run.query.filter_by(file_hash="windowtest-hash").delete()
                _db.session.commit()


class TestCsrfProtection:
    def _csrf_app(self):
        from app import create_app
        app = create_app()
        app.config["TESTING"] = True
        app.config["CSRF_ENABLED"] = True
        return app

    def test_post_without_token_rejected(self):
        app = self._csrf_app()
        with app.test_client() as c:
            response = c.post("/settings", data={"bodyweight_kg": "80"})
            assert response.status_code == 400

    def test_post_with_token_accepted(self):
        app = self._csrf_app()
        with app.test_client() as c:
            page = c.get("/settings")
            import re
            match = re.search(rb'name="_csrf_token" value="([^"]+)"', page.data)
            assert match is not None
            token = match.group(1).decode()
            response = c.post("/settings", data={"bodyweight_kg": "80", "_csrf_token": token})
            assert response.status_code == 302
