"""Insert synthetic demo records without overwriting existing data."""

from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import insert

from app.config import Settings
from app.models import brands, creators, users, workspaces


def seed(connection, workspace="demo"):
    def add(table, **values):
        connection.execute(insert(table).values(**values).on_conflict_do_nothing())

    add(workspaces, id=workspace, name="Simulated agency")
    if not connection.scalar(
        workspaces.select()
        .with_only_columns(workspaces.c.is_demo)
        .where(workspaces.c.id == workspace)
    ):
        raise ValueError("Refusing to seed a non-demo workspace")
    add(users, workspace_id=workspace, id="manager", name="Demo Manager")
    add(brands, workspace_id=workspace, id="fitness", name="Example Fitness")
    add(
        creators,
        workspace_id=workspace,
        id="creator_001",
        name="Demo Creator",
        niche="fitness",
        platforms=["Instagram"],
        availability={"available": True},
        exclusivity={"blocked_brands": [], "max_exclusivity_days": 0},
        minimum_net=Decimal("4500.00"),
        currency="USD",
    )


if __name__ == "__main__":
    settings = Settings()
    if not settings.demo_mode:
        raise SystemExit("Seeding requires DEMO_MODE=true")
    with create_engine(settings.postgres_url(), hide_parameters=True).begin() as conn:
        seed(conn)
