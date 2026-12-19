"""Tests for negotiation_agent tool loop, iteration cap, guardrails, and single repair."""

from __future__ import annotations

import asyncio
import json

import pytest
from app.ai.agents.negotiation_agent import negotiate
from app.ai.errors import AIGuardrailViolation
from app.ai.guardrails import evaluate_proposal_guardrails
from app.ai.providers.base import ToolCallRequest, ToolTurn
from app.ai.providers.fake import FakeProvider
from app.schemas.contracts import Proposal
from app.tools.readonly import invoke


def _tool_runner(snapshot):
    calls = []

    def tools(name, arguments):
        calls.append((name, arguments))
        return invoke(snapshot, name, arguments)

    return tools, calls


def test_tool_loop_executes_backend_tools_and_proposes_feasible_counter(
    sample_context, sample_snapshot
):
    tools, recorded = _tool_runner(sample_snapshot)
    valid_proposal = {
        "action": "counteroffer",
        "recipient": "brand",
        "proposed_budget": "5625.00",
        "currency": "USD",
        "max_exclusivity_days": 30,
        "reason": "Backend feasibility tool showed required gross is USD 5625.00.",
        "draft_message": "To meet the creator's net minimum, could we raise the gross budget to USD 5,625.00?",
        "requires_approval": True,
    }
    provider = FakeProvider(
        tool_turns=[
            ToolTurn(
                tool_calls=(
                    ToolCallRequest(id="c1", name="calculate_feasible_offer", arguments={}),
                    ToolCallRequest(id="c2", name="check_availability", arguments={}),
                )
            ),
            ToolTurn(content=json.dumps(valid_proposal)),
        ]
    )
    proposal = asyncio.run(negotiate(sample_context, tools, provider))
    assert proposal.action == "counteroffer"
    assert proposal.proposed_budget == 5625
    assert [name for name, _ in recorded] == [
        "calculate_feasible_offer",
        "check_availability",
    ]
    assert len(provider.calls) == 2


def test_iteration_cap_forces_final_answer(sample_context, sample_snapshot):
    tools, recorded = _tool_runner(sample_snapshot)
    turns = [
        ToolTurn(
            tool_calls=(
                ToolCallRequest(id=f"c{i}", name="get_deal_terms", arguments={}),
            )
        )
        for i in range(5)
    ]
    final = json.dumps(
        {
            "action": "clarify",
            "recipient": "brand",
            "reason": "Tool iteration cap reached; requesting confirmation.",
            "draft_message": "Could you confirm the target budget and timeline?",
            "requires_approval": True,
        }
    )
    provider = FakeProvider(tool_turns=turns, generate_responses=[final])
    proposal = asyncio.run(
        negotiate(sample_context, tools, provider, max_iterations=2, max_tool_calls=6)
    )
    assert proposal.action == "clarify"
    assert len(recorded) == 2
    assert len([c for c in provider.calls if c["method"] == "generate_with_tools"]) == 2
    assert len([c for c in provider.calls if c["method"] == "generate"]) == 1


def test_guardrail_rejects_below_required_gross_and_regenerates_once(
    sample_context, sample_snapshot
):
    tools, _ = _tool_runner(sample_snapshot)
    bad = json.dumps(
        {
            "action": "counteroffer",
            "recipient": "brand",
            "proposed_budget": "5100.00",
            "currency": "USD",
            "reason": "Too low",
            "draft_message": "Can we do USD 5,100.00?",
            "requires_approval": True,
        }
    )
    fixed = json.dumps(
        {
            "action": "counteroffer",
            "recipient": "brand",
            "proposed_budget": "5625.00",
            "currency": "USD",
            "reason": "Meets required gross from tool.",
            "draft_message": "Could we adjust the gross budget to USD 5,625.00?",
            "requires_approval": True,
        }
    )
    provider = FakeProvider(
        tool_turns=[
            ToolTurn(
                tool_calls=(
                    ToolCallRequest(id="c1", name="calculate_feasible_offer", arguments={}),
                )
            ),
            ToolTurn(content=bad),
        ],
        generate_responses=[fixed],
    )
    proposal = asyncio.run(negotiate(sample_context, tools, provider))
    assert str(proposal.proposed_budget) == "5625.00"
    assert len([c for c in provider.calls if c["method"] == "generate"]) == 1


def test_guardrail_raises_when_regeneration_still_invalid(
    sample_context, sample_snapshot
):
    tools, _ = _tool_runner(sample_snapshot)
    bad = json.dumps(
        {
            "action": "counteroffer",
            "recipient": "brand",
            "proposed_budget": "5000.00",
            "currency": "USD",
            "reason": "Still below required_gross",
            "draft_message": "Hi [Name], we accept on your behalf at USD 5,000.",
            "requires_approval": True,
        }
    )
    provider = FakeProvider(
        tool_turns=[
            ToolTurn(
                tool_calls=(
                    ToolCallRequest(id="c1", name="calculate_feasible_offer", arguments={}),
                )
            ),
            ToolTurn(content=bad),
        ],
        generate_responses=[bad],
    )
    with pytest.raises(AIGuardrailViolation):
        asyncio.run(negotiate(sample_context, tools, provider))


def test_guardrail_catches_placeholders_and_availability_lies(sample_context):
    prop = Proposal(
        action="pitch",
        recipient="creator",
        proposed_budget="5000.00",
        currency="USD",
        reason="Pitching creator",
        draft_message="Hi [Name], the creator is available and the deal is confirmed!",
        requires_approval=True,
    )
    violations = evaluate_proposal_guardrails(
        prop,
        sample_context,
        {"check_availability": {"status": "conflict"}},
    )
    joined = " ".join(violations)
    assert "availability status 'conflict'" in joined
    assert "placeholder" in joined
    assert "confirmation" in joined
    assert "creator availability" in joined


def test_invalid_output_triggers_exactly_one_repair(sample_context, sample_snapshot):
    tools, _ = _tool_runner(sample_snapshot)
    valid = json.dumps(
        {
            "action": "clarify",
            "recipient": "brand",
            "reason": "Need clarification.",
            "draft_message": "Could you clarify the deliverables?",
            "requires_approval": True,
        }
    )
    provider = FakeProvider(
        tool_turns=[ToolTurn(content="{not valid json")],
        generate_responses=[valid],
    )
    proposal = asyncio.run(negotiate(sample_context, tools, provider))
    assert proposal.action == "clarify"
    assert len([c for c in provider.calls if c["method"] == "generate"]) == 1


def test_guardrail_blocks_pitch_when_availability_or_exclusivity_unknown(sample_context):
    prop = Proposal(
        action="pitch",
        recipient="creator",
        proposed_budget="5000.00",
        currency="USD",
        reason="Attempting pitch despite unknown constraints.",
        draft_message="Please confirm your availability for this campaign.",
        requires_approval=True,
    )
    v_avail = evaluate_proposal_guardrails(
        prop, sample_context, {"check_availability": {"status": "unknown"}}
    )
    assert any("availability status 'unknown'" in v for v in v_avail)
    v_excl = evaluate_proposal_guardrails(
        prop, sample_context, {"check_exclusivity": {"status": "unknown"}}
    )
    assert any("exclusivity status 'unknown'" in v for v in v_excl)


def test_prompts_forbid_disclosing_commission_or_floor_to_brand():
    from app.ai.prompts.negotiation import NEGOTIATION_SYSTEM_PROMPT
    from app.ai.prompts.recovery import RECOVERY_SYSTEM_PROMPT

    assert "commission rate" in NEGOTIATION_SYSTEM_PROMPT
    assert "minimum net floor" in NEGOTIATION_SYSTEM_PROMPT
    assert "commission rate" in RECOVERY_SYSTEM_PROMPT
    assert "minimum net floor" in RECOVERY_SYSTEM_PROMPT
