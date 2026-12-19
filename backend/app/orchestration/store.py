from app.models import deals
from app.orchestration.state import check_transition
from sqlalchemy import func, select


def scoped(table, workspace):
    return select(table).where(table.c.workspace_id == workspace)


async def fetch(session, statement):
    return (await session.execute(statement)).mappings().one_or_none()


async def transition(session, row, state, **values):
    """Caller holds the deal row lock for the transaction."""
    check_transition(row.state, state)
    return await fetch(
        session,
        deals.update()
        .where(
            deals.c.workspace_id == row.workspace_id,
            deals.c.id == row.id,
            deals.c.state_version == row.state_version,
        )
        .values(
            state=state,
            state_version=row.state_version + 1,
            last_activity=func.now(),
            **values,
        )
        .returning(deals),
    )
