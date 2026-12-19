"""Integration tests verifying create_adapter(), Gateway compatibility, and fixtures."""

from __future__ import annotations

import asyncio
import json
from inspect import iscoroutinefunction
from pathlib import Path

import pytest
from app.ai.adapter import DealPilotAIAdapter, create_adapter
from app.ai.providers.base import ToolCallRequest, ToolTurn
from app.ai.providers.fake import FakeProvider
from app.orchestration.adapters import Gateway
from app.schemas.contracts import (
    ConversationMessage,
    EmailAnalysis,
    Evidence,
    IncomingEmail,
    Interpretation,
)

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


def test_create_adapter_is_sync_and_exposes_async_interface(monkeypatch):
    monkeypatch.setenv("AI_MODE", "live")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test-key-integration-0001")
    monkeypatch.setenv("OPENROUTER_PRIMARY_MODEL", "nvidia/nemotron-3.5-super-vl:free")
    monkeypatch.setenv("OPENROUTER_FALLBACK_MODEL", "nvidia/nemotron-3.5-lightning:free")
    assert not iscoroutinefunction(create_adapter)
    adapter = create_adapter()
    for method_name in (
        "analyze_email",
        "interpret_response",
        "negotiate",
        "recover_deal",
    ):
        assert iscoroutinefunction(getattr(adapter, method_name))


def test_gateway_end_to_end_with_fake_provider(ai_config, sample_snapshot):
    complete = IncomingEmail.model_validate_json(
        (FIXTURES / "CompleteEmail.json").read_text()
    )
    reply_raw = json.loads((FIXTURES / "CreatorReply.json").read_text())
    reply_msg = ConversationMessage(
        event_id=reply_raw["event_id"],
        sender_role=reply_raw["sender_role"],
        content=reply_raw["body"],
        timestamp=reply_raw["received_at"],
    )

    fake = FakeProvider(
        structured_responses=[
            EmailAnalysis(
                classification="sponsorship",
                campaign_terms={
                    "budget": "6000.00",
                    "currency": "USD",
                    "deliverables": ["two Instagram Reels"],
                    "deadline": "2030-06-01T00:00:00Z",
                    "payment_terms": "Net 30",
                    "usage_rights": "Organic only",
                    "exclusivity_days": 0,
                },
                evidence=(
                    Evidence(field="budget", source_event_id=complete.event_id, excerpt="USD 6000"),
                    Evidence(field="currency", source_event_id=complete.event_id, excerpt="USD"),
                    Evidence(field="deliverables", source_event_id=complete.event_id, excerpt="two Instagram Reels"),
                    Evidence(field="deadline", source_event_id=complete.event_id, excerpt="2030-06-01 UTC"),
                    Evidence(field="payment_terms", source_event_id=complete.event_id, excerpt="Net 30"),
                    Evidence(field="usage_rights", source_event_id=complete.event_id, excerpt="Organic only"),
                    Evidence(field="exclusivity_days", source_event_id=complete.event_id, excerpt="No exclusivity"),
                ),
                risks=(),
                missing_fields=(),
            ),
            Interpretation(
                intent="object",
                terms={"budget": "6500.00", "currency": "USD"},
                summary="Creator requests USD 6500 gross.",
            ),
        ],
        tool_turns=[
            ToolTurn(
                tool_calls=(
                    ToolCallRequest(id="t1", name="calculate_feasible_offer", arguments={}),
                )
            ),
            ToolTurn(
                content=json.dumps(
                    {
                        "action": "counteroffer",
                        "recipient": "brand",
                        "proposed_budget": "6500.00",
                        "currency": "USD",
                        "max_exclusivity_days": 30,
                        "reason": "Creator requested USD 6500 gross; within policy gross_limit.",
                        "draft_message": "Could you approve USD 6,500.00 gross with other terms unchanged?",
                        "requires_approval": True,
                    }
                )
            ),
            ToolTurn(
                tool_calls=(
                    ToolCallRequest(id="t2", name="get_waiting_party", arguments={}),
                )
            ),
            ToolTurn(
                content=json.dumps(
                    {
                        "action": "follow_up",
                        "recipient": "brand",
                        "reason": "Brand has not replied to the USD 6500 counteroffer.",
                        "draft_message": "Following up on the USD 6,500.00 gross proposal when you have a chance.",
                        "requires_approval": True,
                    }
                )
            ),
        ],
    )

    gateway = Gateway(DealPilotAIAdapter(fake, ai_config), timeout=15)

    async def run():
        analysis = await gateway.analyze_email(complete)
        assert analysis.classification == "sponsorship"
        ctx = gateway.context_from_snapshot("deal-1", sample_snapshot)
        interp = await gateway.interpret_response(reply_msg, ctx)
        assert interp.intent == "object"
        proposal, calls = await gateway.propose("deal-1", sample_snapshot)
        assert proposal.action == "counteroffer"
        assert calls == ("calculate_feasible_offer",)
        recovery, rec_calls = await gateway.propose("deal-1", sample_snapshot, recovery=True)
        assert recovery.action == "follow_up"
        assert rec_calls == ("get_waiting_party",)

    asyncio.run(run())


@pytest.mark.live
def test_live_smoke_skipped_by_default():
    from app.ai.smoke import _run

    assert asyncio.run(_run()) == 0
