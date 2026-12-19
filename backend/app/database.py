from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import Settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings: Settings = app.state.settings
    if not settings.database_url.get_secret_value():
        app.state.sessions = None
        yield
        return
    engine = create_async_engine(
        settings.postgres_url(),
        pool_pre_ping=True,
        pool_size=3,
        max_overflow=0,
        hide_parameters=True,
        connect_args={"connect_timeout": 5},
    )
    app.state.sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield
    finally:
        await engine.dispose()


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    if request.app.state.sessions is None:
        raise RuntimeError("Database is not configured")
    async with request.app.state.sessions() as session:
        yield session  # Callers explicitly scope writes with session.begin().
