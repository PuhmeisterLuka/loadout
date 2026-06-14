import base64

import pytest

from app import create_app


@pytest.fixture
def auth_client(monkeypatch):
    monkeypatch.setenv("LOADOUT_USERNAME", "alice")
    monkeypatch.setenv("LOADOUT_PASSWORD", "secret")
    app = create_app()
    app.config["TESTING"] = True
    app.config["CSRF_ENABLED"] = False
    with app.test_client() as c:
        yield c


def _auth_header(user: str, pw: str) -> dict:
    raw = f"{user}:{pw}".encode()
    return {"Authorization": "Basic " + base64.b64encode(raw).decode()}


class TestBasicAuth:
    def test_no_credentials_returns_401(self, auth_client):
        response = auth_client.get("/")
        assert response.status_code == 401
        assert "WWW-Authenticate" in response.headers

    def test_wrong_credentials_returns_401(self, auth_client):
        response = auth_client.get("/", headers=_auth_header("alice", "wrong"))
        assert response.status_code == 401

    def test_correct_credentials_pass(self, auth_client):
        response = auth_client.get("/", headers=_auth_header("alice", "secret"))
        assert response.status_code == 200


class TestAuthDisabledByDefault:
    def test_open_when_env_unset(self, monkeypatch):
        monkeypatch.delenv("LOADOUT_USERNAME", raising=False)
        monkeypatch.delenv("LOADOUT_PASSWORD", raising=False)
        app = create_app()
        app.config["TESTING"] = True
        with app.test_client() as c:
            assert c.get("/").status_code == 200
