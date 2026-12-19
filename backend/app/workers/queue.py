"""Short PostgreSQL leases for local scripted jobs only."""

import asyncio
import logging
from datetime import timedelta

from app.models import deals, jobs, workspaces
from app.orchestration.demo import process
from app.orchestration.recovery import scan_due
from app.orchestration.store import fetch, scoped
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import SQLAlchemyError

MAX_ATTEMPTS = 3
TASK = "demo_fixture"
log = logging.getLogger(__name__)


async def claim(sessions):
    async with sessions.begin() as session:
        job = await fetch(
            session,
            select(jobs)
            .join(workspaces, jobs.c.workspace_id == workspaces.c.id)
            .where(
                workspaces.c.is_demo,
                jobs.c.task == TASK,
                or_(
                    and_(jobs.c.status == "queued", jobs.c.available_at <= func.now()),
                    and_(jobs.c.status == "running", jobs.c.lease_until <= func.now()),
                ),
            )
            .order_by(jobs.c.available_at, jobs.c.id)
            .limit(1)
            .with_for_update(skip_locked=True, of=jobs),
        )
        if job is None:
            return None
        return await fetch(
            session,
            jobs.update()
            .where(jobs.c.workspace_id == job.workspace_id, jobs.c.id == job.id)
            .values(
                status="running",
                attempts=job.attempts + 1,
                lease_until=func.now() + timedelta(seconds=30),
            )
            .returning(jobs),
        )


async def finish(sessions, claim_row):
    async with sessions.begin() as session:
        job = await fetch(
            session,
            scoped(jobs, claim_row.workspace_id)
            .where(
                jobs.c.id == claim_row.id,
                jobs.c.status == "running",
                jobs.c.attempts == claim_row.attempts,
                jobs.c.lease_until > func.now(),
            )
            .with_for_update(),
        )
        if not job:
            return
        row = await fetch(
            session,
            scoped(deals, job.workspace_id)
            .where(deals.c.id == job.deal_id)
            .with_for_update(),
        )
        status, error = "completed", None
        if job.attempts > MAX_ATTEMPTS:
            status, error = "failed", "attempt_limit"
        elif row.state_version != (job.payload or {}).get("version"):
            status, error = "failed", "stale_version"
        else:
            try:
                async with session.begin_nested():
                    await process(session, job, row)
            except Exception as exc:  # noqa: BLE001 - isolate each job and roll back its savepoint
                log.warning("Demo job failed (%s)", type(exc).__name__)
                status = "queued" if job.attempts < MAX_ATTEMPTS else "failed"
                error = "processing_error"
        await session.execute(
            jobs.update()
            .where(jobs.c.workspace_id == job.workspace_id, jobs.c.id == job.id)
            .values(
                status=status,
                error_code=error,
                lease_until=None,
                available_at=func.now()
                + timedelta(seconds=2 ** min(job.attempts, MAX_ATTEMPTS)),
            )
        )


async def run_one(sessions):
    job = await claim(sessions)
    if job:
        await finish(sessions, job)
    return job is not None


async def worker(sessions, idle_hours):
    loop = asyncio.get_running_loop()
    next_scan = 0
    while True:
        try:
            if loop.time() >= next_scan:
                await scan_due(sessions, idle_hours)
                next_scan = loop.time() + 60
            if not await run_one(sessions):
                await asyncio.sleep(0.5)
        except (SQLAlchemyError, OSError):
            log.warning("Demo queue unavailable")
            await asyncio.sleep(5)
