import asyncio
from types import SimpleNamespace

import pytest
from app.config import Settings
from app.orchestration import startup
from app.orchestration.dispatch import ScriptedProposals
from app.workers import queue


class FakeAdapter(ScriptedProposals):
    async def analyze_email(self, email):
        raise AssertionError("Startup must not call inference")

    async def interpret_response(self, message, context):
        raise AssertionError("Startup must not call inference")


def settings(**overrides):
    return Settings(
        _env_file=None,
        **(
            dict(
                database_url="postgresql:///dealpilot_test",
                demo_mode=True,
                demo_worker=True,
                render=False,
                zero_cost_mode=True,
                ai_mode="live",
                ai_adapter_factory="app.ai.adapter:create_adapter",
            )
            | overrides
        ),
    )


def test_scripted_never_imports_live_adapter(monkeypatch):
    def forbidden(module):
        pytest.fail("Scripted mode imported the live adapter")

    monkeypatch.setattr(startup, "import_module", forbidden)
    assert startup.load_live_adapter(settings(ai_mode="scripted")) is None


def test_live_loads_factory_once(monkeypatch):
    adapter = FakeAdapter()
    calls = []

    def factory():
        calls.append("factory")
        return adapter

    def module(name):
        assert name == "app.ai.adapter"
        return SimpleNamespace(create_adapter=factory)

    monkeypatch.setattr(startup, "import_module", module)
    assert startup.load_live_adapter(settings()) is adapter
    assert calls == ["factory"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"zero_cost_mode": False},
        {"database_url": ""},
        {"demo_mode": False},
        {"demo_worker": False},
        {"render": True, "demo_access_key": "short"},
        {"ai_adapter_factory": ""},
        {"ai_adapter_factory": "os:system"},
        {"ai_adapter_factory": "app.ai.adapter:bad-name"},
    ],
)
def test_live_invalid_configuration_never_imports(monkeypatch, overrides):
    def forbidden(module):
        pytest.fail("Invalid configuration imported the live adapter")

    monkeypatch.setattr(startup, "import_module", forbidden)
    with pytest.raises(RuntimeError):
        startup.load_live_adapter(settings(**overrides))


def test_live_adapter_failure_is_sanitized(monkeypatch):
    def broken():
        raise ValueError("mock-secret-must-not-be-logged")

    monkeypatch.setattr(
        startup, "import_module",
        lambda _: SimpleNamespace(create_adapter=broken),
    )
    with pytest.raises(RuntimeError, match="Live AI adapter initialization failed") as error:
        startup.load_live_adapter(settings())
    assert "mock-secret" not in str(error.value)
    assert error.value.__suppress_context__


def test_live_requires_full_async_interface(monkeypatch):
    monkeypatch.setattr(
        startup, "import_module",
        lambda _: SimpleNamespace(create_adapter=ScriptedProposals),
    )
    with pytest.raises(RuntimeError, match="Live AI adapter initialization failed"):
        startup.load_live_adapter(settings())


@pytest.mark.parametrize("live", [False, True])
def test_worker_shares_gateway(monkeypatch, live):
    seen = []
    adapter = FakeAdapter() if live else None

    async def consume(sessions, proposals, idle_hours, messages=None):
        seen.append((proposals, idle_hours, messages))

    monkeypatch.setattr(queue, "consume", consume)
    asyncio.run(queue.worker(object(), 48, 2, adapter))
    assert len(seen) == 2
    assert seen[0][0] is seen[1][0]
    assert {idle for _, idle, _ in seen} == {48, None}
    for gateway, _, messages in seen:
        if live:
            assert gateway.adapter is adapter
            assert messages is gateway
        else:
            assert isinstance(gateway.adapter, ScriptedProposals)
            assert messages is None


def test_lifespan_passes_adapter_to_worker(monkeypatch):
    import threading

    from app import database
    from app.main import create_app
    from fastapi.testclient import TestClient

    adapter = FakeAdapter()
    seen = []
    ready = threading.Event()

    monkeypatch.setattr(
        startup, "import_module",
        lambda _: SimpleNamespace(create_adapter=lambda: adapter),
    )

    async def fake_worker(sessions, idle_hours, concurrency, loaded=None):
        seen.append(loaded)
        ready.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(database, "worker", fake_worker)
    # Creating the SQLAlchemy engine is lazy; no database calls are needed.
    with TestClient(create_app(settings())):
        assert ready.wait(2)
        assert seen == [adapter]
