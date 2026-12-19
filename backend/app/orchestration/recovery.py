"""Recovery retains the waiting state until a follow-up is ready for review."""

from app.models import deals, jobs
from app.orchestration.store import fetch, scoped
from sqlalchemy import func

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
