"""Recovery retains the waiting state until a follow-up is ready for review."""

from datetime import timedelta

from app.models import deals, jobs, workspaces
from app.orchestration.store import fetch, scoped
from sqlalchemy import func, select

WAITING = ("AWAITING_CREATOR", "AWAITING_BRAND")


async def schedule(db, row, *, manual):
    """Caller owns the deal lock. One job per waiting version."""
    key = f"recover:{row.id}:{row.state_version}"
    prior = await fetch(
        db, scoped(jobs, row.workspace_id).where(jobs.c.idempotency_key == key)
    )
    if prior:
        return prior.id
    await db.execute(
        deals.update()
        .where(deals.c.workspace_id == row.workspace_id, deals.c.id == row.id)
        .values(
            stalled_at=func.now(),
            recovery={
                "resume": row.state,
                "manual": manual,
                "version": row.state_version,
            },
        )
    )
    return await db.scalar(
        jobs.insert()
        .values(
            workspace_id=row.workspace_id,
            deal_id=row.id,
            task="demo_fixture",
            idempotency_key=key,
            payload={"version": row.state_version, "kind": "recover"},
        )
        .returning(jobs.c.id)
    )


async def scan_due(sessions, idle_hours):
    """Bound each transaction and skip deals already in another worker's hands."""
    async with sessions.begin() as db:
        due = (
            select(deals)
            .join(workspaces, deals.c.workspace_id == workspaces.c.id)
            .where(
                workspaces.c.is_demo,
                deals.c.state.in_(WAITING),
                deals.c.stalled_at.is_(None),
                deals.c.last_activity <= func.now() - timedelta(hours=idle_hours),
            )
            .order_by(deals.c.last_activity, deals.c.id)
            .limit(25)
            .with_for_update(of=deals, skip_locked=True)
        )
        rows = (await db.execute(due)).mappings().all()
        for row in rows:
            await schedule(db, row, manual=False)
        return len(rows)
