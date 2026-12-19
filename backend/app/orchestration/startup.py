"""Load a trusted, teammate-owned adapter only when explicitly enabled."""

from importlib import import_module
from inspect import iscoroutinefunction

from app.config import Settings
from app.orchestration.adapters import AgentAdapter

_METHODS = ("analyze_email", "interpret_response", "negotiate", "recover_deal")


def load_live_adapter(settings: Settings) -> AgentAdapter | None:
    if settings.ai_mode == "scripted":
        return None
    if not settings.zero_cost_mode:
        raise RuntimeError("Live demo requires ZERO_COST_MODE=true")
    if not (
        settings.demo_mode
        and settings.demo_worker
        and settings.database_url.get_secret_value()
    ):
        raise RuntimeError("Live demo requires a database and the enabled demo worker")
    if settings.render and len(settings.demo_access_key.get_secret_value()) < 32:
        raise RuntimeError("Hosted live demo requires a protected demo session key")

    # This is trusted operator configuration, never a request parameter.
    # Factory must be synchronous, accept no arguments and make no network calls.
    module, sep, name = settings.ai_adapter_factory.partition(":")
    if (
        not sep
        or not module.startswith("app.")
        or not all(part.isidentifier() for part in module.split("."))
        or not name.isidentifier()
    ):
        raise RuntimeError("Set AI_ADAPTER_FACTORY to app.<module>:<factory>")
    try:
        factory = getattr(import_module(module), name)
        if not callable(factory) or iscoroutinefunction(factory):
            raise TypeError("Factory must be synchronous")
        adapter = factory()
        if not all(
            iscoroutinefunction(getattr(adapter, method, None))
            for method in _METHODS
        ):
            raise TypeError("Incomplete adapter interface")
    except Exception:
        # Import/provider initialization exceptions can contain credentials.
        raise RuntimeError("Live AI adapter initialization failed") from None
    return adapter
