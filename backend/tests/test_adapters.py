import asyncio
from types import SimpleNamespace

import pytest
from app.orchestration.adapters import Gateway
from app.tools.readonly import ToolSnapshot
from pydantic import ValidationError


def snapshot():
    return ToolSnapshot(
        context={
            "state": "NEGOTIATING",
            "state_version": 5,
            "creator": None,
            "deal": {"terms": {"budget": 6000, "currency": "USD"}},
            "permitted_recipients": ["brand"],
        },
        history=[],
    )


def test_tool_limit():
    async def negotiate(context, tools):
        assert context.state_version == 5
        assert context.deal_id == "deal"
        for _ in range(7):
            assert tools("get_deal_terms", {})["budget"] == "6000"

    gateway = Gateway(SimpleNamespace(negotiate=negotiate))
    with pytest.raises(ValueError, match="limit"):
        asyncio.run(gateway.propose("deal", snapshot()))


def test_adapter_cannot_confirm():
    async def negotiate(context, tools):
        return {"action": "confirm", "requires_approval": False}

    with pytest.raises(ValidationError):
        asyncio.run(
            Gateway(SimpleNamespace(negotiate=negotiate)).propose("deal", snapshot())
        )


def test_deadline():
    async def slow(context, tools):
        await asyncio.sleep(1)

    with pytest.raises(TimeoutError):
        asyncio.run(
            Gateway(SimpleNamespace(recover_deal=slow), timeout=0.01).propose(
                "deal", snapshot(), recovery=True
            )
        )


def test_parallel_cap():
    active = peak = 0

    async def negotiate(context, tools):
        nonlocal active, peak
        active += 1
        peak = max(active, peak)
        await asyncio.sleep(0.01)
        active -= 1
        return {
            "action": "clarify",
            "recipient": "brand",
            "requires_approval": True,
            "reason": "Missing terms",
            "draft_message": "Deadline?",
        }

    async def run():
        gateway = Gateway(SimpleNamespace(negotiate=negotiate))
        await asyncio.gather(*(gateway.propose(str(i), snapshot()) for i in range(6)))

    asyncio.run(run())
    assert peak == 2


@pytest.mark.parametrize(
    ("source", "excerpt"),
    [("other", "USD 6000"), ("demo", "USD 8000"), ("demo", "USD 6000")],
)
def test_email_provenance(source, excerpt):
    from app.schemas.contracts import IncomingEmail

    email = IncomingEmail(
        event_id="demo",
        sender="brand@example.test",
        subject="Fitness",
        body="We offer USD 6000.",
        received_at="2026-12-19T18:00:00Z",
    )

    async def analyze_email(email):
        return {
            "classification": "sponsorship",
            "campaign_terms": {"budget": "6000"},
            "evidence": [
                {"source_event_id": source, "field": "budget", "excerpt": excerpt}
            ],
            "risks": [],
            "missing_fields": ["currency"],
        }

    gateway = Gateway(SimpleNamespace(analyze_email=analyze_email))
    if source == "demo" and excerpt == "USD 6000":
        assert asyncio.run(gateway.analyze_email(email)).campaign_terms.currency is None
    else:
        with pytest.raises(ValueError, match="Evidence"):
            asyncio.run(gateway.analyze_email(email))


def test_unknown_adapter_never_falls_back():
    with pytest.raises(RuntimeError, match="unavailable"):
        asyncio.run(Gateway(SimpleNamespace()).analyze_email(None))


def test_interpretation_keeps_conditional_acceptance_distinct():
    from app.schemas.contracts import ConversationMessage, NegotiationContext

    message = ConversationMessage(
        event_id="demo",
        content="Yes if exclusivity is dropped.",
        sender_role="creator",
        timestamp="2026-12-19T18:00:00Z",
    )
    context = NegotiationContext(
        deal_id="deal",
        state_version=1,
        campaign_terms={},
        creator_profile={},
        financial_constraints={},
        conversation_history=[message],
        agency_policy={},
    )

    async def interpret_response(message, context):
        return {
            "intent": "conditional_accept",
            "terms": {"exclusivity_days": 0},
            "summary": "Requests no exclusivity.",
        }

    gateway = Gateway(SimpleNamespace(interpret_response=interpret_response))
    result = asyncio.run(gateway.interpret_response(message, context))
    assert result.intent == "conditional_accept"
    assert context.campaign_terms.exclusivity_days is None
