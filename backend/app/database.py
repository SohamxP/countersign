import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import Settings
from app.orchestration.startup import load_live_adapter
from app.workers.queue import worker


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings: Settings = app.state.settings
    adapter = load_live_adapter(settings)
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
    task = (
        asyncio.create_task(
            worker(
                app.state.sessions,
                settings.recovery_idle_hours,
                settings.max_concurrent_llm_requests,
                adapter,
            )
        )
        if settings.demo_mode and settings.demo_worker
        else None
    )
    try:
        yield
    finally:
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        await engine.dispose()


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    if request.app.state.sessions is None:
        raise HTTPException(503, "Database unavailable")
    async with request.app.state.sessions() as session:
        yield session  # Callers explicitly scope writes with session.begin().
