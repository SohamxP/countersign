import pytest
from app.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient


def test_health_without_database():
    with TestClient(create_app(Settings(database_url=""))) as client:
        assert client.get("/api/health").json() == {"status": "ok"}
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
        assert client.get("/api/health").json() == {"status": "ok"}
        for path in (
            "/api",
            "/api/unknown",
            "/assets/missing",
            "/missing.js",
            "/outside",
            "/%2e%2e/private",
        ):
            assert client.get(path).status_code == 404
