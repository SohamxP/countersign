from typing import Literal

from pydantic import PositiveInt, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: SecretStr = SecretStr("")
    demo_mode: bool = True
    render: bool = False
    demo_access_key: SecretStr = SecretStr("")
    demo_worker: bool = True
    recovery_idle_hours: PositiveInt = 48
    zero_cost_mode: bool = True
    ai_mode: Literal["scripted", "live"] = "scripted"
    ai_adapter_factory: str = ""
    max_concurrent_llm_requests: PositiveInt = 2

    def postgres_url(self) -> URL:
        try:
            url = make_url(self.database_url.get_secret_value())
            if url.drivername in {"postgres", "postgresql", "postgresql+psycopg"}:
                return url.set(drivername="postgresql+psycopg")
        except (ArgumentError, ValueError):
            pass
        raise ValueError("Set DATABASE_URL to a PostgreSQL connection URI")
