"""Tests for AIConfig free-only enforcement, validation, and secret redaction."""

from __future__ import annotations

import pytest
from app.ai.config import (
    ALLOWED_FREE_MODELS,
    AIConfig,
    load_config,
    validate_free_model,
)
from app.ai.errors import AIConfigError, redact_secret


@pytest.mark.parametrize(
    "bad_model",
    [
        "",
        "openrouter/free",
        "openai/gpt-4o",
        "nex-agi/nex-n2-pro",
        "nex-agi/nex-n2-pro:free",
        "anthropic/claude-3.5-sonnet:free",
        "scaledown/toolcall:free",
        "liquid/lfm-3-1.7b:free",
        "z-ai/glm-5.3:free",
    ],
)
def test_rejects_non_free_or_disallowed_models(bad_model: str):
    with pytest.raises(AIConfigError):
        validate_free_model(bad_model)
    with pytest.raises(ValueError):
        AIConfig(ai_mode="test", primary_model=bad_model)


def test_accepts_allowlisted_free_models():
    for model in ALLOWED_FREE_MODELS:
        assert model.endswith(":free")
        assert validate_free_model(model) == model


def test_live_mode_requires_api_key(monkeypatch):
    monkeypatch.setenv("AI_MODE", "live")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    with pytest.raises(AIConfigError, match="OPENROUTER_API_KEY"):
        load_config(load_dotenv_files=False)


def test_repr_and_safe_summary_redact_key():
    secret = "sk-or-super-secret-value-123456"
    cfg = AIConfig(ai_mode="live", openrouter_api_key=secret)
    assert secret not in repr(cfg)
    assert "[REDACTED]" in repr(cfg)
    assert secret not in str(cfg.safe_summary())
    assert cfg.safe_summary()["api_key_configured"] is True


def test_rejects_non_openrouter_base_url():
    with pytest.raises(AIConfigError, match="OpenRouter"):
        AIConfig(
            ai_mode="test",
            openrouter_base_url="https://api.openai.com/v1",
        )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"timeout": 0},
        {"timeout": -5},
        {"max_retries": 0},
        {"max_tool_iterations": 0},
        {"daily_request_budget": 0},
        {"requests_per_minute": 0},
        {"timeout": True},
    ],
)
def test_rejects_non_positive_numeric_limits(kwargs):
    with pytest.raises(AIConfigError):
        AIConfig(ai_mode="test", **kwargs)


def test_redact_secret_scrubs_patterns():
    raw = "Authorization: Bearer abc.def.ghi key=sk-or-v1-abcdefgh12345678"
    cleaned = redact_secret(raw)
    assert "abc.def.ghi" not in cleaned
    assert "abcdefgh12345678" not in cleaned


def test_ordered_model_list_and_backward_compat(monkeypatch):
    monkeypatch.setenv("AI_MODE", "test")
    monkeypatch.setenv(
        "OPENROUTER_MODELS",
        "google/gemma-4-31b-it:free,google/gemma-4-26b-a4b-it:free,nvidia/nemotron-3.5-lightning:free",
    )
    cfg = load_config(load_dotenv_files=False)
    assert cfg.models == (
        "google/gemma-4-31b-it:free",
        "google/gemma-4-26b-a4b-it:free",
        "nvidia/nemotron-3.5-lightning:free",
    )
    assert cfg.primary_model == "google/gemma-4-31b-it:free"
    assert cfg.fallback_model == "google/gemma-4-26b-a4b-it:free"

    monkeypatch.delenv("OPENROUTER_MODELS")
    monkeypatch.setenv("OPENROUTER_PRIMARY_MODEL", "nvidia/nemotron-3.5-super-vl:free")
    monkeypatch.setenv("OPENROUTER_FALLBACK_MODEL", "nvidia/nemotron-3.5-lightning:free")
    cfg_compat = load_config(load_dotenv_files=False)
    assert cfg_compat.models == (
        "nvidia/nemotron-3.5-super-vl:free",
        "nvidia/nemotron-3.5-lightning:free",
    )


def test_ordered_model_list_rejects_non_free(monkeypatch):
    monkeypatch.setenv("AI_MODE", "test")
    monkeypatch.setenv(
        "OPENROUTER_MODELS",
        "google/gemma-4-31b-it:free,openai/gpt-4o",
    )
    with pytest.raises(AIConfigError):
        load_config(load_dotenv_files=False)


def test_per_model_capability_flags():
    gemma = ALLOWED_FREE_MODELS["google/gemma-4-31b-it:free"]
    assert gemma["tools"] is True
    assert gemma["json_object"] is True
    assert gemma["reasoning_control"] is True
    assert gemma["max_output_tokens"] > 0
    assert "reasoning" in gemma["extra_params"]
