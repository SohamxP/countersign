"""Environment loading, strict free-model allowlist, and redacted AIConfig."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv

from app.ai.errors import AIConfigError

OPENROUTER_DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_PRIMARY_MODEL = "google/gemma-4-31b-it:free"
DEFAULT_FALLBACK_MODEL = "google/gemma-4-26b-a4b-it:free"
DEFAULT_MODELS: tuple[str, ...] = (
    "google/gemma-4-31b-it:free",
    "google/gemma-4-26b-a4b-it:free",
    "nvidia/nemotron-3.5-lightning:free",
)

# Explicit allowlist of verified free OpenRouter models and their capabilities.
# Verified via GET /api/v1/models and /models/{id}/endpoints.
# Never add `openrouter/free` (random routing) or any paid model.
ALLOWED_FREE_MODELS: dict[str, dict[str, Any]] = {
    "google/gemma-4-31b-it:free": {
        "tools": True,
        "json_schema": False,
        "json_object": True,
        "reasoning_control": True,
        "max_output_tokens": 1536,
        "extra_params": {"reasoning": {"enabled": False, "exclude": True}},
    },
    "google/gemma-4-26b-a4b-it:free": {
        "tools": True,
        "json_schema": False,
        "json_object": True,
        "reasoning_control": True,
        "max_output_tokens": 1536,
        "extra_params": {"reasoning": {"enabled": False, "exclude": True}},
    },
    "nvidia/nemotron-3.5-lightning:free": {
        "tools": True,
        "json_schema": False,
        "json_object": False,
        "reasoning_control": True,
        "max_output_tokens": 1536,
        "extra_params": {"reasoning": {"enabled": False, "exclude": True}},
    },
    "nvidia/nemotron-3.5-super-vl:free": {
        "tools": True,
        "json_schema": True,
        "json_object": True,
        "reasoning_control": True,
        "max_output_tokens": 2048,
        "extra_params": {"reasoning": {"effort": "minimal", "exclude": True}},
    },
    "prime-intellect/intellect-4:free": {
        "tools": True,
        "json_schema": True,
        "json_object": True,
        "reasoning_control": True,
        "max_output_tokens": 2048,
        "extra_params": {"reasoning": {"effort": "minimal", "exclude": True}},
    },
}

# Hard cap enforced by backend/app/orchestration/adapters.py Gateway.propose
GATEWAY_MAX_TOOL_CALLS = 6


def validate_free_model(model: str, *, role: str = "model") -> str:
    """Enforce that a model ID is non-empty, ends in ':free', and is allowlisted."""
    if not isinstance(model, str) or not model.strip():
        raise AIConfigError(f"{role} must be a non-empty free model ID")
    model_id = model.strip()
    if model_id == "openrouter/free":
        raise AIConfigError(
            f"{role} cannot be 'openrouter/free' (random routing breaks reproducibility)"
        )
    if not model_id.endswith(":free"):
        raise AIConfigError(
            f"{role} '{model_id}' rejected: every model ID must end in ':free'"
        )
    if model_id not in ALLOWED_FREE_MODELS:
        allowed = ", ".join(sorted(ALLOWED_FREE_MODELS))
        raise AIConfigError(
            f"{role} '{model_id}' is not in ALLOWED_FREE_MODELS ({allowed})"
        )
    return model_id


def model_capabilities(model: str) -> dict[str, Any]:
    """Return capability flags for an allowlisted free model."""
    model_id = validate_free_model(model)
    return dict(ALLOWED_FREE_MODELS[model_id])


def _parse_positive_int(raw: str | int, name: str) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise AIConfigError(f"{name} must be a positive integer") from exc
    if value <= 0:
        raise AIConfigError(f"{name} must be a positive integer (got {value})")
    return value


def _parse_bool(raw: str | bool | None, default: bool = False) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _parse_agent_mode(raw: str | None, name: str) -> Literal["prefetch", "agentic"]:
    val = (raw or "prefetch").strip().lower()
    if val not in {"prefetch", "agentic"}:
        raise AIConfigError(f"{name} must be 'prefetch' or 'agentic' (got {raw!r})")
    return val  # type: ignore[return-value]


@dataclass(frozen=True)
class AIConfig:
    """Immutable AI layer configuration with secret-redacting __repr__."""

    ai_mode: str = "live"
    openrouter_api_key: str = field(default="", repr=False)
    openrouter_base_url: str = OPENROUTER_DEFAULT_BASE_URL
    primary_model: str = DEFAULT_PRIMARY_MODEL
    fallback_model: str = DEFAULT_FALLBACK_MODEL
    models: tuple[str, ...] = ()
    negotiation_mode: Literal["prefetch", "agentic"] = "prefetch"
    recovery_mode: Literal["prefetch", "agentic"] = "prefetch"
    timeout: int = 60
    max_retries: int = 2
    max_tool_iterations: int = 4
    max_tool_calls: int = GATEWAY_MAX_TOOL_CALLS
    daily_request_budget: int = 45
    requests_per_minute: int = 15
    dev_cache: bool = False
    dev_cache_dir: str = ".ai_cache"
    app_referer: str = "https://github.com/SohamxP/dealpilot"
    app_title: str = "DealPilot"

    def __post_init__(self) -> None:
        if self.models:
            validated = tuple(
                validate_free_model(m, role=f"OPENROUTER_MODELS[{i}]")
                for i, m in enumerate(self.models)
            )
            object.__setattr__(self, "models", validated)
            if self.primary_model == DEFAULT_PRIMARY_MODEL and validated:
                object.__setattr__(self, "primary_model", validated[0])
            if self.fallback_model == DEFAULT_FALLBACK_MODEL and len(validated) > 1:
                object.__setattr__(self, "fallback_model", validated[1])
            validate_free_model(self.primary_model, role="OPENROUTER_PRIMARY_MODEL")
            validate_free_model(self.fallback_model, role="OPENROUTER_FALLBACK_MODEL")
        else:
            p = validate_free_model(self.primary_model, role="OPENROUTER_PRIMARY_MODEL")
            f = validate_free_model(self.fallback_model, role="OPENROUTER_FALLBACK_MODEL")
            object.__setattr__(self, "models", tuple(dict.fromkeys((p, f))))

        if self.negotiation_mode not in {"prefetch", "agentic"}:
            raise AIConfigError("AI_NEGOTIATION_MODE must be 'prefetch' or 'agentic'")
        if self.recovery_mode not in {"prefetch", "agentic"}:
            raise AIConfigError("AI_RECOVERY_MODE must be 'prefetch' or 'agentic'")

        if not self.openrouter_base_url.startswith("https://openrouter.ai/"):
            raise AIConfigError(
                "OPENROUTER_BASE_URL must point to https://openrouter.ai/ (API-only OpenRouter)"
            )

        for field_name in (
            "timeout",
            "max_retries",
            "max_tool_iterations",
            "max_tool_calls",
            "daily_request_budget",
            "requests_per_minute",
        ):
            value = getattr(self, field_name)
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise AIConfigError(f"{field_name} must be a positive integer")

        if self.ai_mode == "live" and not self.openrouter_api_key.strip():
            raise AIConfigError(
                "OPENROUTER_API_KEY must be set when AI_MODE=live"
            )

    def __repr__(self) -> str:
        key_state = "[REDACTED]" if self.openrouter_api_key else "<empty>"
        return (
            f"AIConfig(ai_mode={self.ai_mode!r}, "
            f"openrouter_api_key={key_state!r}, "
            f"openrouter_base_url={self.openrouter_base_url!r}, "
            f"primary_model={self.primary_model!r}, "
            f"fallback_model={self.fallback_model!r}, "
            f"models={self.models!r}, "
            f"negotiation_mode={self.negotiation_mode!r}, "
            f"recovery_mode={self.recovery_mode!r}, "
            f"timeout={self.timeout!r}, "
            f"max_retries={self.max_retries!r}, "
            f"max_tool_iterations={self.max_tool_iterations!r}, "
            f"max_tool_calls={self.max_tool_calls!r}, "
            f"daily_request_budget={self.daily_request_budget!r}, "
            f"requests_per_minute={self.requests_per_minute!r}, "
            f"dev_cache={self.dev_cache!r})"
        )

    def safe_summary(self) -> dict[str, Any]:
        """Return a non-secret dict representation suitable for logs."""
        return {
            "ai_mode": self.ai_mode,
            "primary_model": self.primary_model,
            "fallback_model": self.fallback_model,
            "models": list(self.models),
            "negotiation_mode": self.negotiation_mode,
            "recovery_mode": self.recovery_mode,
            "timeout": self.timeout,
            "max_retries": self.max_retries,
            "max_tool_iterations": self.max_tool_iterations,
            "max_tool_calls": self.max_tool_calls,
            "daily_request_budget": self.daily_request_budget,
            "requests_per_minute": self.requests_per_minute,
            "dev_cache": self.dev_cache,
            "api_key_configured": bool(self.openrouter_api_key.strip()),
        }


def _load_env_files() -> None:
    """Load backend/.env and repo-root .env without overriding real env vars."""
    here = Path(__file__).resolve()
    backend_env = here.parents[2] / ".env"
    root_env = here.parents[3] / ".env"
    if backend_env.is_file():
        load_dotenv(backend_env, override=False)
    if root_env.is_file():
        load_dotenv(root_env, override=False)


def load_config(*, load_dotenv_files: bool = True) -> AIConfig:
    """Load and validate AIConfig from environment variables."""
    if load_dotenv_files:
        _load_env_files()

    env = os.environ
    ai_mode = env.get("AI_MODE", "live").strip().lower()
    api_key = env.get("OPENROUTER_API_KEY", "").strip()
    base_url = env.get("OPENROUTER_BASE_URL", OPENROUTER_DEFAULT_BASE_URL).strip()

    models_raw = env.get("OPENROUTER_MODELS", "").strip()
    if models_raw:
        models = tuple(
            dict.fromkeys(m.strip() for m in models_raw.split(",") if m.strip())
        )
        if not models:
            raise AIConfigError("OPENROUTER_MODELS was set but empty")
        primary = models[0]
        fallback = models[1] if len(models) > 1 else models[0]
    else:
        primary_env = env.get("OPENROUTER_PRIMARY_MODEL", "").strip()
        fallback_env = env.get("OPENROUTER_FALLBACK_MODEL", "").strip()
        if primary_env or fallback_env:
            primary = primary_env or DEFAULT_PRIMARY_MODEL
            fallback = fallback_env or DEFAULT_FALLBACK_MODEL
            models = tuple(dict.fromkeys((primary, fallback)))
        else:
            models = DEFAULT_MODELS
            primary = models[0]
            fallback = models[1]

    negotiation_mode = _parse_agent_mode(
        env.get("AI_NEGOTIATION_MODE"), "AI_NEGOTIATION_MODE"
    )
    recovery_mode = _parse_agent_mode(
        env.get("AI_RECOVERY_MODE"), "AI_RECOVERY_MODE"
    )
    timeout = _parse_positive_int(env.get("AI_TIMEOUT", "60"), "AI_TIMEOUT")
    max_retries = _parse_positive_int(env.get("AI_MAX_RETRIES", "2"), "AI_MAX_RETRIES")
    max_tool_iterations = _parse_positive_int(
        env.get("AI_MAX_TOOL_ITERATIONS", "4"), "AI_MAX_TOOL_ITERATIONS"
    )
    max_tool_calls = min(
        GATEWAY_MAX_TOOL_CALLS,
        _parse_positive_int(
            env.get("AI_MAX_TOOL_CALLS", str(GATEWAY_MAX_TOOL_CALLS)),
            "AI_MAX_TOOL_CALLS",
        ),
    )
    daily_budget = _parse_positive_int(
        env.get("AI_DAILY_REQUEST_BUDGET", "45"), "AI_DAILY_REQUEST_BUDGET"
    )
    rpm = _parse_positive_int(
        env.get("AI_REQUESTS_PER_MINUTE", "15"), "AI_REQUESTS_PER_MINUTE"
    )
    dev_cache = _parse_bool(env.get("AI_DEV_CACHE"), default=False)
    dev_cache_dir = env.get("AI_DEV_CACHE_DIR", ".ai_cache").strip() or ".ai_cache"

    return AIConfig(
        ai_mode=ai_mode,
        openrouter_api_key=api_key,
        openrouter_base_url=base_url,
        primary_model=primary,
        fallback_model=fallback,
        models=models,
        negotiation_mode=negotiation_mode,
        recovery_mode=recovery_mode,
        timeout=timeout,
        max_retries=max_retries,
        max_tool_iterations=max_tool_iterations,
        max_tool_calls=max_tool_calls,
        daily_request_budget=daily_budget,
        requests_per_minute=rpm,
        dev_cache=dev_cache,
        dev_cache_dir=dev_cache_dir,
    )
