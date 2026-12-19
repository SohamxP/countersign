"""Unit tests for the OpenRouter data-driven model probe."""

from __future__ import annotations

from app.ai.probe import evaluate_and_rank_models, parse_model_size_b


def test_parse_model_size_b():
    assert parse_model_size_b("google/gemma-4-31b-it:free") == 31.0
    assert parse_model_size_b("google/gemma-4-26b-a4b-it:free") == 26.0
    assert parse_model_size_b("liquid/lfm-3-1.7b:free") == 1.7


def test_probe_filters_and_ranks_models():
    models = [
        {
            "id": "openrouter/free",
            "pricing": {"prompt": "0", "completion": "0"},
            "supported_parameters": ["tools", "response_format"],
            "context_length": 100000,
        },
        {
            "id": "openai/gpt-4o",
            "pricing": {"prompt": "0.000005", "completion": "0.000015"},
            "supported_parameters": ["tools", "response_format"],
            "context_length": 128000,
        },
        {
            "id": "scaledown/toolcall:free",
            "pricing": {"prompt": "0", "completion": "0"},
            "supported_parameters": ["tools"],
            "context_length": 1000000,
        },
        {
            "id": "liquid/lfm-3-1.7b:free",
            "pricing": {"prompt": "0", "completion": "0"},
            "supported_parameters": ["tools", "response_format"],
            "context_length": 262144,
        },
        {
            "id": "qwen/qwen3-4b:free",
            "pricing": {"prompt": "0", "completion": "0"},
            "supported_parameters": ["tools", "reasoning"],
            "context_length": 32768,
        },
        {
            "id": "google/gemma-4-31b-it:free",
            "name": "Google: Gemma 4 31B (free)",
            "pricing": {"prompt": "0", "completion": "0"},
            "supported_parameters": ["tools", "response_format", "reasoning"],
            "context_length": 262144,
        },
        {
            "id": "nvidia/nemotron-3.5-lightning:free",
            "name": "NVIDIA: Nemotron 3.5 Lightning (free)",
            "description": "3B active parameters",
            "pricing": {"prompt": "0", "completion": "0"},
            "supported_parameters": ["tools", "reasoning"],
            "context_length": 1000000,
        },
    ]
    endpoints = {
        "qwen/qwen3-4b:free": [],  # dead endpoint
        "google/gemma-4-31b-it:free": [{"status": 0, "uptime_last_30m": 100.0}],
        "nvidia/nemotron-3.5-lightning:free": [{"status": 0, "uptime_last_30m": 100.0}],
    }
    res = evaluate_and_rank_models(models, endpoints)
    ids = [c["id"] for c in res["candidates"]]
    assert ids == [
        "google/gemma-4-31b-it:free",
        "nvidia/nemotron-3.5-lightning:free",
    ]
    excluded_ids = {e["id"]: e["reason"] for e in res["excluded"]}
    assert "openrouter/free" in excluded_ids
    assert "scaledown/toolcall:free" in excluded_ids
    assert "liquid/lfm-3-1.7b:free" in excluded_ids
    assert "qwen/qwen3-4b:free" in excluded_ids
    assert "openai/gpt-4o" not in excluded_ids  # filtered before :free check
