"""Tests for response_agent reply interpretation."""

from __future__ import annotations

import asyncio

import pytest
from app.ai.agents.response_agent import interpret_response
from app.ai.providers.fake import FakeProvider
from app.schemas.contracts import ConversationMessage, Interpretation


@pytest.mark.parametrize(
    ("text", "expected_intent", "terms"),
    [
        ("I accept USD 6500 gross with all other campaign terms unchanged.", "accept", {"budget": "6500", "currency": "USD"}),
        ("Interested, subject to approval by our legal team.", "conditional_accept", {}),
        ("Could we raise the gross budget to USD 6500?", "object", {"budget": "6500", "currency": "USD"}),
        ("No thanks, we will pass on this campaign.", "decline", {}),
        ("What are the usage rights for the Stories?", "clarify", {}),
        ("Hmm, let's see maybe later.", "unknown", {}),
    ],
)
def test_interpretation_intents(sample_context, text, expected_intent, terms):
    msg = ConversationMessage(
        event_id="evt-reply",
        sender_role="creator",
        content=text,
        timestamp="2026-12-20T12:00:00Z",
    )
    provider = FakeProvider(
        structured_responses=[
            Interpretation(
                intent=expected_intent,
                terms=terms,
                summary=f"Reply classified as {expected_intent}.",
            )
        ]
    )
    result = asyncio.run(interpret_response(msg, sample_context, provider))
    assert result.intent == expected_intent
    assert "<untrusted_message>" in provider.calls[0]["messages"][1]["content"]
