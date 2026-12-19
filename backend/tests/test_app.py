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
