import os
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from app.config import Settings
from app.main import create_app
from app.models import creators, deals, jobs, messages, workspaces
from app.seed import seed
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError


@pytest.fixture
def settings():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to a migrated test database")
    return Settings(database_url=url)


@pytest.fixture
def db(settings):
    engine = create_engine(settings.postgres_url(), hide_parameters=True)
    with engine.connect() as conn, conn.begin() as tx:
        yield conn
        tx.rollback()
    engine.dispose()


def test_readiness(settings):
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/ready").status_code == 200


def test_demo(db):
    workspace = str(uuid4())
    seed(db, workspace)
    seed(db, workspace)
    amount = db.execute(
        select(creators.c.minimum_net).where(creators.c.workspace_id == workspace)
    ).scalar_one()
    assert isinstance(amount, Decimal) and amount == Decimal("4500.00")


def test_isolation_and_deduplication(db):
    first, second = str(uuid4()), str(uuid4())
    seed(db, first)
    db.execute(workspaces.insert().values(id=second, name="Other"))
    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(deals.insert().values(workspace_id=second, creator_id="creator_001"))
    for workspace in (first, second):
        db.execute(deals.insert().values(workspace_id=workspace, id="deal"))
        for statement in (
            messages.insert().values(
                workspace_id=workspace,
                deal_id="deal",
                event_id="email",
                occurred_at=datetime.now(UTC),
                sender_role="brand",
                direction="incoming",
                content="Demo",
            ),
            jobs.insert().values(
                workspace_id=workspace,
                deal_id="deal",
                task="analysis",
                idempotency_key="email",
            ),
        ):
            db.execute(statement)
            with pytest.raises(IntegrityError), db.begin_nested():
                db.execute(statement)
