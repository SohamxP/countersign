"""Tests for OpenRouterProvider: 429, retries, fallback, free-only enforcement, JSON extraction."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from app.ai.config import AIConfig
from app.ai.errors import AIConfigError, AIProviderError, AIQuotaExhausted
from app.ai.providers.base import extract_json_text, strip_reasoning
from app.ai.providers.openrouter import OpenRouterProvider
from app.ai.quota import QuotaTracker
from pydantic import BaseModel


class _StatusError(Exception):
    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.status_code = status_code


class _FakeCompletions:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def _resp(content: str, *, tool_calls=None, in_tok=10, out_tok=5):
    message = SimpleNamespace(content=content, tool_calls=tool_calls or [])
    usage = SimpleNamespace(prompt_tokens=in_tok, completion_tokens=out_tok)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)


def _make_provider(outcomes, **cfg_overrides):
    cfg_defaults = {
        "ai_mode": "test",
        "openrouter_api_key": "sk-or-secret-test-key-9999",
        "primary_model": "nvidia/nemotron-3.5-super-vl:free",
        "fallback_model": "nvidia/nemotron-3.5-lightning:free",
        "max_retries": 2,
    }
    cfg_defaults.update(cfg_overrides)
    cfg = AIConfig(**cfg_defaults)
    completions = _FakeCompletions(outcomes)
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    sleeps = []

    async def fake_sleep(delay: float):
        sleeps.append(delay)

    quota = QuotaTracker(daily_budget=45, requests_per_minute=15)
    provider = OpenRouterProvider(
        cfg,
        quota=quota,
        client=client,
        sleep_fn=fake_sleep,
        jitter_fn=lambda a, b: 0.0,
    )
    return provider, completions, sleeps, quota


def test_never_sends_non_free_model():
    provider, completions, _, _ = _make_provider([_resp("hi")])
    with pytest.raises(AIConfigError):
        asyncio.run(
            provider.generate(
                [{"role": "user", "content": "hi"}],
                model="openai/gpt-4o",
            )
        )
    assert completions.calls == []


def test_429_does_not_retry_and_counts_quota():
    provider, completions, sleeps, quota = _make_provider(
        [_StatusError("rate limit", 429), _resp("should not run")]
    )
    with pytest.raises(AIQuotaExhausted):
        asyncio.run(provider.generate([{"role": "user", "content": "hello"}]))
    assert len(completions.calls) == 1
    assert sleeps == []
    assert quota.used_today() == 1


def test_5xx_retries_with_backoff_and_counts_each_attempt():
    provider, completions, sleeps, quota = _make_provider(
        [
            _StatusError("upstream 502", 502),
            _StatusError("upstream 500", 500),
            _resp("recovered"),
        ]
    )
    result = asyncio.run(provider.generate([{"role": "user", "content": "hi"}]))
    assert result == "recovered"
    assert len(completions.calls) == 3
    assert len(sleeps) == 2
    assert quota.used_today() == 3


def test_5xx_exhausts_retries_and_raises_provider_error():
    provider, completions, _, quota = _make_provider(
        [
            _StatusError("down 500", 500),
            _StatusError("down 500", 500),
            _StatusError("down 500", 500),
        ],
        models=("nvidia/nemotron-3.5-super-vl:free",),
    )
    with pytest.raises(AIProviderError):
        asyncio.run(provider.generate([{"role": "user", "content": "hi"}]))
    assert len(completions.calls) == 3
    assert quota.used_today() == 3


def test_repeated_5xx_falls_back_to_next_model():
    provider, completions, _, quota = _make_provider(
        [
            _StatusError("down 500", 500),
            _StatusError("down 500", 500),
            _StatusError("down 500", 500),
            _resp("served by fallback"),
        ],
        models=(
            "google/gemma-4-31b-it:free",
            "google/gemma-4-26b-a4b-it:free",
        ),
    )
    result = asyncio.run(provider.generate([{"role": "user", "content": "hi"}]))
    assert result == "served by fallback"
    assert [c["model"] for c in completions.calls] == [
        "google/gemma-4-31b-it:free",
        "google/gemma-4-31b-it:free",
        "google/gemma-4-31b-it:free",
        "google/gemma-4-26b-a4b-it:free",
    ]
    assert quota.used_today() == 4


def test_404_switches_once_to_fallback_free_model():
    provider, completions, _, quota = _make_provider(
        [_StatusError("model not found", 404), _resp("from fallback")]
    )
    result = asyncio.run(provider.generate([{"role": "user", "content": "hi"}]))
    assert result == "from fallback"
    assert len(completions.calls) == 2
    assert completions.calls[0]["model"] == "nvidia/nemotron-3.5-super-vl:free"
    assert completions.calls[1]["model"] == "nvidia/nemotron-3.5-lightning:free"
    assert quota.used_today() == 2


def test_404_model_is_remembered_to_save_quota():
    provider, completions, _, quota = _make_provider(
        [
            _StatusError("model not found", 404),
            _resp("first fallback"),
            _resp("second skips dead primary"),
        ]
    )
    assert asyncio.run(provider.generate([{"role": "user", "content": "1"}])) == "first fallback"
    assert asyncio.run(provider.generate([{"role": "user", "content": "2"}])) == "second skips dead primary"
    assert [c["model"] for c in completions.calls] == [
        "nvidia/nemotron-3.5-super-vl:free",
        "nvidia/nemotron-3.5-lightning:free",
        "nvidia/nemotron-3.5-lightning:free",
    ]
    assert quota.used_today() == 3


def test_empty_response_is_not_cached(tmp_path):
    provider, completions, _, _ = _make_provider(
        [_resp(""), _resp("real")],
        dev_cache=True,
        dev_cache_dir=str(tmp_path),
    )
    assert asyncio.run(provider.generate([{"role": "user", "content": "x"}])) == ""
    assert asyncio.run(provider.generate([{"role": "user", "content": "x"}])) == "real"
    assert len(completions.calls) == 2


def test_404_on_both_models_raises_provider_error():
    provider, completions, _, _ = _make_provider(
        [_StatusError("not found", 404), _StatusError("not found", 404)]
    )
    with pytest.raises(AIProviderError):
        asyncio.run(provider.generate([{"role": "user", "content": "hi"}]))
    assert len(completions.calls) == 2


def test_structured_output_uses_json_schema_only_when_supported():
    class Tiny(BaseModel):
        ok: bool

    provider1, comp1, _, _ = _make_provider([_resp('{"ok": true}')])
    out1 = asyncio.run(
        provider1.generate_structured([{"role": "user", "content": "go"}], Tiny)
    )
    assert out1.ok is True
    assert "response_format" in comp1.calls[0]

    provider2, comp2, _, _ = _make_provider(
        [_resp('<think>reasoning</think>\n```json\n{"ok": true}\n```')],
        primary_model="nvidia/nemotron-3.5-lightning:free",
    )
    out2 = asyncio.run(
        provider2.generate_structured([{"role": "user", "content": "go"}], Tiny)
    )
    assert out2.ok is True
    assert "response_format" not in comp2.calls[0]


def test_strips_think_and_extracts_json():
    raw = '<think>internal</think> Here it is:\n```json\n{"a": 1, "b": "hi {x}"}\n```\nThanks!'
    assert strip_reasoning(raw).startswith("Here it is:")
    assert extract_json_text(raw) == '{"a": 1, "b": "hi {x}"}'


def test_error_message_redacts_api_key():
    provider, _, _, _ = _make_provider(
        [_StatusError("bad key sk-or-secret-test-key-9999", 401)]
    )
    with pytest.raises(AIProviderError) as exc_info:
        asyncio.run(provider.generate([{"role": "user", "content": "hi"}]))
    assert "sk-or-secret-test-key-9999" not in str(exc_info.value)


def test_reasoning_param_and_max_tokens_applied_per_model():
    provider, completions, _, _ = _make_provider(
        [_resp("ok")],
        models=("google/gemma-4-31b-it:free",),
    )
    asyncio.run(provider.generate([{"role": "user", "content": "hi"}], max_tokens=256))
    call = completions.calls[0]
    assert call["max_tokens"] == 256
    assert call["extra_body"] == {"reasoning": {"enabled": False, "exclude": True}}


def test_cache_key_respects_prompt_version_and_model(tmp_path):
    provider, completions, _, _ = _make_provider(
        [_resp("r1"), _resp("r1_v2")],
        models=("google/gemma-4-31b-it:free",),
        dev_cache=True,
        dev_cache_dir=str(tmp_path),
    )
    assert (
        asyncio.run(
            provider.generate([{"role": "user", "content": "hi"}], prompt_version="1")
        )
        == "r1"
    )
    # Identical prompt_version hits cache
    assert (
        asyncio.run(
            provider.generate([{"role": "user", "content": "hi"}], prompt_version="1")
        )
        == "r1"
    )
    # Bumped prompt_version misses cache
    assert (
        asyncio.run(
            provider.generate([{"role": "user", "content": "hi"}], prompt_version="2")
        )
        == "r1_v2"
    )
    assert len(completions.calls) == 2


def test_ledger_records_phase_spend(tmp_path):
    from app.ai.ledger import get_daily_ledger_spend, record_ledger_spend

    ledger_path = tmp_path / "ledger.json"
    record_ledger_spend(
        ledger_path, phase="B", requests=6, model="gemma", day="2026-12-19"
    )
    record_ledger_spend(
        ledger_path, phase="D", requests=4, model="gemma", day="2026-12-19"
    )
    assert get_daily_ledger_spend(ledger_path, day="2026-12-19") == 10


def test_per_job_trace_on_retry_and_rate_limit():
    from app.orchestration.diagnostics import Trace, current

    response = _resp("ok")
    response.model = "nvidia/nemotron-3.5-super-vl:free"
    provider, _, _, _ = _make_provider(
        [TimeoutError(), response, _StatusError("private", 429)]
    )

    async def run():
        trace = Trace()
        token = current.set(trace)
        try:
            await provider.generate([])
            assert (trace.requests, trace.retries, trace.models) == (
                2,
                1,
                [response.model],
            )
            assert (trace.input_tokens, trace.output_tokens) == (10, 5)
            with pytest.raises(AIQuotaExhausted):
                await provider.generate([])
            assert trace.requests == 3 and trace.stopped == "rate_limited"
            assert "private" not in trace.summary()
        finally:
            current.reset(token)

    asyncio.run(run())
