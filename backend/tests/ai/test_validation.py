"""Tests for validation, float normalization, and bounded single-retry JSON repair."""

from __future__ import annotations

import asyncio

import pytest
from app.ai.errors import AIOutputInvalid
from app.ai.providers.fake import FakeProvider
from app.ai.validation import normalize_money_fields, validate_or_repair
from app.schemas.contracts import Proposal


VALID_PROPOSAL_JSON = """{
  "action": "counteroffer",
  "recipient": "brand",
  "proposed_budget": "5625.00",
  "currency": "USD",
  "max_exclusivity_days": 30,
  "reason": "Creator minimum net requires higher gross.",
  "draft_message": "Could we raise the gross budget to USD 5,625?",
  "requires_approval": true
}"""


def test_valid_json_and_fenced_json():
    provider = FakeProvider()
    res = asyncio.run(validate_or_repair(VALID_PROPOSAL_JSON, Proposal, provider, []))
    assert str(res.proposed_budget) == "5625.00"
    assert provider.calls == []

    fenced = f"<think>drafting</think>\n```json\n{VALID_PROPOSAL_JSON}\n```"
    res2 = asyncio.run(validate_or_repair(fenced, Proposal, provider, []))
    assert res2.action == "counteroffer"
    assert provider.calls == []


def test_float_money_normalized_without_losing_invalid_precision():
    assert normalize_money_fields({"proposed_budget": 5625.0}) == {
        "proposed_budget": "5625.0"
    }
    assert normalize_money_fields({"proposed_budget": 1.123}) == {
        "proposed_budget": "1.123"
    }


def test_invalid_json_triggers_exactly_one_repair_and_succeeds():
    provider = FakeProvider(generate_responses=[VALID_PROPOSAL_JSON])
    res = asyncio.run(validate_or_repair("{bad json", Proposal, provider, []))
    assert res.requires_approval is True
    assert len(provider.calls) == 1


def test_invalid_after_repair_raises_output_invalid():
    provider = FakeProvider(generate_responses=['{"action": "confirm"}'])
    with pytest.raises(AIOutputInvalid):
        asyncio.run(validate_or_repair("{bad json", Proposal, provider, []))
    assert len(provider.calls) == 1
