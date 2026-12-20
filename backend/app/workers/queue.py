"""Short PostgreSQL leases for isolated synthetic demo jobs."""

import asyncio
import logging
from datetime import timedelta
from time import monotonic

from app.orchestration.diagnostics import Trace, current
from app.models import agent_runs, deals, jobs, workspaces
from app.orchestration.adapters import Gateway
from app.orchestration.demo import process, stage
from app.orchestration.dispatch import ScriptedProposals, dispatch
from app.orchestration import live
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
                lease_until=func.now() + timedelta(seconds=60),
            )
            .returning(jobs),
        )


async def finish(sessions, claim_row, gateway=None, message_gateway=None):
    trace = Trace()
    token = current.set(trace)
    try:
        return await _finish(sessions, claim_row, gateway, message_gateway, trace)
    finally:
        current.reset(token)


async def _finish(sessions, claim_row, gateway, message_gateway, trace):
    proposal_only = (claim_row.payload or {}).get("kind") in {"recover", "negotiate"}
    injected = message_gateway is not None and not proposal_only
    proposal_gateway = message_gateway if message_gateway is not None else gateway
    uses_adapter = message_gateway is not None or (
        proposal_only
        and proposal_gateway is not None
        and type(proposal_gateway.adapter) is not ScriptedProposals
    )
    started = monotonic()
    proposal = None
    prepared = None
    tools = ()
    if proposal_only and claim_row.attempts <= MAX_ATTEMPTS:
        try:
            result = await dispatch(
                sessions, claim_row, proposal_gateway or Gateway(ScriptedProposals())
            )
            if result:
                proposal, tools = result
        except Exception as exc:  # noqa: BLE001 - adapter failures use bounded retries below
            if trace.requests and not trace.stopped:
                trace.stopped = (
                    "gateway_timeout"
                    if isinstance(exc, TimeoutError)
                    else "adapter_error"
                )
            log.warning("Proposal unavailable (%s)", type(exc).__name__)
    if injected and claim_row.attempts <= MAX_ATTEMPTS:
        try:
            # Stay within the 60-second job lease, including two
            # sequential model calls. Writeback checks the lease again.
            async with asyncio.timeout(52):
                prepared = await live.prepare(sessions, claim_row, message_gateway)
            if prepared:
                tools = prepared.tools
        except Exception as exc:  # noqa: BLE001
            if trace.requests and not trace.stopped:
                trace.stopped = (
                    "gateway_timeout"
                    if isinstance(exc, TimeoutError)
                    else "adapter_error"
                )
            log.warning("Message adapter unavailable (%s)", type(exc).__name__)
    async with sessions.begin() as session:
        job = await fetch(
            session,
            scoped(jobs, claim_row.workspace_id)
            .where(
                jobs.c.id == claim_row.id,
                jobs.c.status == "running",
                jobs.c.attempts == claim_row.attempts,
                jobs.c.lease_until > func.clock_timestamp(),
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
        # Locks may have waited beyond the lease. now() is transaction-start time.
        if await session.scalar(select(func.clock_timestamp())) >= job.lease_until:
            return
        status, error = "completed", None
        if job.attempts > MAX_ATTEMPTS:
            status, error = "failed", "attempt_limit"
        elif row.state_version != (job.payload or {}).get("version"):
            status, error = "failed", "stale_version"
        elif trace.stopped:
            status, error = "failed", trace.stopped
        else:
            try:
                async with session.begin_nested():
                    if proposal_only:
                        if not proposal:
                            raise ValueError("No proposal available")
                        await stage(session, row, proposal)
                    elif injected:
                        if prepared is None:
                            raise ValueError("No message result available")
                        await live.apply(session, job, row, prepared)
                    else:
                        await process(session, job, row)
            except Exception as exc:  # noqa: BLE001 - isolate each job and roll back its savepoint
                log.warning("Demo job failed (%s)", type(exc).__name__)
                status = "queued" if job.attempts < MAX_ATTEMPTS else "failed"
                error = "processing_error"
        payload = job.payload or {}
        task = payload.get("kind", "adapter_message" if injected else "fixture_message")
        run_id = await session.scalar(
            agent_runs.insert()
            .values(
                workspace_id=job.workspace_id,
                deal_id=job.deal_id,
                task=task,
                provider="openrouter"
                if trace.requests
                else ("injected-adapter" if uses_adapter else "local-demo"),
                model=",".join(trace.models)
                or ("unreported" if uses_adapter else "scripted"),
                input_tokens=trace.input_tokens,
                output_tokens=trace.output_tokens,
                latency_ms=round((monotonic() - started) * 1000),
                tools=list(tools or trace.tools),
                outcome=status,
                error_code=error,
                summary=trace.summary() + " " + (error or status)
                if uses_adapter
                else {
                    "completed": "Simulation processed.",
                    "queued": "Simulation retry scheduled.",
                    "failed": "Simulation stopped.",
                }[status],
            )
            .returning(agent_runs.c.id)
        )
        await session.execute(
            jobs.update()
            .where(jobs.c.workspace_id == job.workspace_id, jobs.c.id == job.id)
            .values(
                status=status,
                payload={**payload, "runs": [*payload.get("runs", []), run_id]},
                error_code=error,
                lease_until=None,
                available_at=func.now()
                + timedelta(seconds=2 ** min(job.attempts, MAX_ATTEMPTS)),
            )
        )


async def run_one(sessions, gateway=None, message_gateway=None):
    job = await claim(sessions)
    if job:
        await finish(sessions, job, gateway, message_gateway)
    return job is not None


async def worker(sessions, idle_hours, concurrency, adapter=None):
    # All live calls (including recovery) share one semaphore.
    gateway = Gateway(
        adapter if adapter is not None else ScriptedProposals(), concurrency
    )
    message_gateway = gateway if adapter is not None else None
    # Leave one of the three database connections available for API requests.
    async with asyncio.TaskGroup() as group:
        for index in range(min(2, concurrency)):
            group.create_task(
                consume(
                    sessions,
                    gateway,
                    idle_hours if index == 0 else None,
                    message_gateway,
                )
            )


async def consume(sessions, gateway, idle_hours, message_gateway=None):
    loop = asyncio.get_running_loop()
    next_scan = 0
    while True:
        try:
            if idle_hours is not None and loop.time() >= next_scan:
                await scan_due(sessions, idle_hours)
                next_scan = loop.time() + 60
            if not await run_one(sessions, gateway, message_gateway):
                await asyncio.sleep(0.5)
        except (SQLAlchemyError, OSError):
            log.warning("Demo queue unavailable")
            await asyncio.sleep(5)
