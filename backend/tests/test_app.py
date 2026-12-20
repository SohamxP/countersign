import pytest
from app.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient


def test_health_without_database():
    with TestClient(create_app(Settings(database_url=""))) as client:
        assert client.get("/api/health").json() == {"status": "ok", "ai_mode": "scripted"}
        assert client.get("/openapi.json").json()["info"]["title"] == "Countersign"
        assert client.get("/api/ready").status_code == 503


def test_config():
    settings = Settings(
        database_url="postgres://user:secret@localhost/db?sslmode=require"
    )
    assert "secret" not in str(settings)
    assert settings.postgres_url().drivername == "postgresql+psycopg"
    assert settings.postgres_url().query["sslmode"] == "require"
    with pytest.raises(ValueError, match="DATABASE_URL"):
        Settings(database_url="sqlite:///local.db").postgres_url()


def test_ui_fallback(tmp_path):
    from app.api.ui import install_ui

    root = tmp_path / "dist"
    root.mkdir()
    (root / "index.html").write_text("DealPilot UI")
    (root / "client.js").write_text("client")
    (tmp_path / "private").write_text("secret")
    (root / "outside").symlink_to(tmp_path / "private")
    app = create_app(Settings(database_url=""))
    install_ui(app, root)
    with TestClient(app) as client:
        assert client.get("/deals/one").text == "DealPilot UI"
        assert client.get("/client.js").text == "client"
        assert client.get("/api/health").json() == {"status": "ok", "ai_mode": "scripted"}
        for path in (
            "/api",
            "/api/unknown",
            "/assets/missing",
            "/missing.js",
            "/outside",
            "/%2e%2e/private",
        ):
            assert client.get(path).status_code == 404


@pytest.mark.parametrize(
    ("enabled", "secret", "supplied", "expected"),
    [
        (False, "", "", "404"),
        (True, "", "", "503"),
        (True, "tiny", "tiny", "503"),
        (True, "a" * 32, "wrong", "401"),
    ],
)
def test_hosted_demo_gate(enabled, secret, supplied, expected):
    settings = Settings(
        database_url="", render=True, demo_mode=enabled, demo_access_key=secret
    )
    with TestClient(create_app(settings)) as client:
        response = client.post("/api/demo/sessions", headers={"X-Demo-Key": supplied})
        assert response.status_code == int(expected)
        assert "Database" not in response.text
        assert client.get("/api/health").status_code == 200


def test_live_health_is_public_and_minimal_before_jobs(monkeypatch):
    monkeypatch.setattr("app.database.load_live_adapter", lambda settings: None)
    settings = Settings(database_url="", ai_mode="live", demo_access_key="private")
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/health").json() == {"status": "ok", "ai_mode": "live"}
        assert client.get("/api/ready").status_code == 503
