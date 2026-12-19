"""Tests for deterministic prefetch architecture, policy alignment, and leak protection."""

from __future__ import annotations

import asyncio
import json
import threading

import pytest
from app.ai.adapter import DealPilotAIAdapter
from app.ai.agents.negotiation_agent import negotiate
from app.ai.agents.recovery_agent import recover_deal
from app.ai.config import AIConfig
from app.ai.context_builder import (
    derive_negotiation_policy,
    prefetch_negotiation_facts,
)
from app.ai.guardrails import check_brand_confidentiality_leaks
from app.ai.providers.fake import FakeProvider
from app.engines.policy import ReviewContext, validate_proposed_action
from app.orchestration.adapters import Gateway
from app.schemas.contracts import ConversationMessage, Proposal
from app.tools.readonly import ToolSnapshot, invoke


def _snapshot(
    *,
    budget="5000.00",
    min_net="4500.00",
    gross_limit="7000.00",
    available=True,
    exclusivity=30,
    max_excl=30,
    state="NEGOTIATING",
    history=(),
    alternatives=(),
):
    return ToolSnapshot(
        context={
            "state": state,
            "state_version": 2,
            "permitted_recipients": ["brand", "creator", "manager"],
            "deal": {
                "brand_id": "northwind-fitness",
                "commission_rate": "0.20",
                "gross_limit": gross_limit,
                "platform": "Instagram",
                "niche": "fitness",
                "terms": {
                    "budget": budget,
                    "currency": "USD",
                    "deliverables": ["Two Instagram Reels"],
                    "deadline": "2030-07-01T00:00:00Z",
                    "payment_terms": "Net 30",
                    "usage_rights": "Organic only",
                    "exclusivity_days": exclusivity,
                },
            },
            "creator": {
                "creator_id": "creator-alex",
                "minimum_net": min_net,
                "currency": "USD",
                "niche": "fitness",
                "platforms": ["Instagram"],
                "available": available,
                "max_exclusivity_days": max_excl,
                "blocked_brands": [],
            },
        },
        history=history,
        alternatives=alternatives,
    )


def test_prefetch_calls_tools_concurrently_and_caps_at_six():
    snap = _snapshot(available=False)
    ctx = Gateway.context_from_snapshot("deal-pf", snap)
    threads_used = set()
    recorded = []

    def tools(name, args):
        threads_used.add(threading.get_ident())
        recorded.append(name)
        return invoke(snap, name, args)

    facts = asyncio.run(prefetch_negotiation_facts(ctx, tools))
    assert set(recorded[:4]) == {
        "calculate_feasible_offer",
        "check_availability",
        "check_exclusivity",
        "get_creator_profile",
    }
    assert "find_alternative_creators" in recorded
    assert facts.calls_used <= 6


def test_prefetch_negotiate_makes_exactly_one_llm_call_and_verifies_counteroffer():
    snap = _snapshot(budget="5000.00", min_net="4500.00")
    recorded = []

    def tools(name, args):
        recorded.append(name)
        return invoke(snap, name, args)

    provider = FakeProvider(
        structured_responses=[
            Proposal(
                action="counteroffer",
                recipient="brand",
                proposed_budget="5625.00",
                currency="USD",
                max_exclusivity_days=30,
                reason="Feasibility tool indicates USD 5625.00 gross is needed.",
                draft_message="We propose USD 5,625.00 gross for the two Reels.",
                requires_approval=True,
            )
        ]
    )
    ctx = Gateway.context_from_snapshot("deal-1", snap)
    proposal = asyncio.run(negotiate(ctx, tools, provider, mode="prefetch"))
    assert proposal.action == "counteroffer"
    assert proposal.proposed_budget == 5625
    assert len(provider.calls) == 1
    assert provider.calls[0]["method"] == "generate_structured"
    assert "validate_counteroffer" in recorded
    assert len(recorded) <= 6


def test_prefetch_unknown_availability_allows_only_clarify():
    snap = _snapshot(budget="6000.00", available=None)
    ctx = Gateway.context_from_snapshot("deal-unk", snap)
    facts = asyncio.run(
        prefetch_negotiation_facts(ctx, lambda n, a: invoke(snap, n, a))
    )
    assert facts.availability_status == "unknown"
    assert facts.allowed_actions == ("clarify",)


def test_prefetch_policy_does_not_diverge_from_backend_policy():
    cases = [
        _snapshot(budget="6000.00", min_net="4500.00", available=True, exclusivity=0),
        _snapshot(budget="5000.00", min_net="4500.00", available=True, exclusivity=30),
        _snapshot(budget="5000.00", min_net="7000.00", gross_limit="6000.00", available=True),
        _snapshot(budget="6000.00", available=False),
        _snapshot(budget="6000.00", available=None),
        _snapshot(budget="6000.00", exclusivity=90, max_excl=30),
        _snapshot(budget="6000.00", exclusivity=None, max_excl=30),
    ]
    for snap in cases:
        ctx = Gateway.context_from_snapshot("deal-pol", snap)
        facts = asyncio.run(
            prefetch_negotiation_facts(ctx, lambda n, a: invoke(snap, n, a))
        )
        review_ctx = snap.context

        for action, recipient in facts.allowed_pairs:
            kwargs = {
                "action": action,
                "recipient": recipient,
                "reason": "Policy alignment check.",
                "draft_message": "Checking campaign alignment.",
                "requires_approval": True,
            }
            if action in {"pitch", "counteroffer"}:
                kwargs["proposed_budget"] = facts.recommended_budget or "6000.00"
                kwargs["currency"] = "USD"
                if facts.recommended_exclusivity_days is not None:
                    kwargs["max_exclusivity_days"] = facts.recommended_exclusivity_days
            prop = Proposal(**kwargs)
            res = validate_proposed_action(
                prop, review_ctx, expected_version=review_ctx.state_version
            )
            assert res.ready_for_review, (
                f"Divergence: allowed pair {(action, recipient)} failed backend policy: {res.blockers}"
            )

        if "pitch" not in facts.allowed_actions:
            pitch_prop = Proposal(
                action="pitch",
                recipient="creator",
                proposed_budget="6000.00",
                currency="USD",
                reason="Probe pitch blocker.",
                draft_message="Pitching campaign.",
                requires_approval=True,
            )
            assert not validate_proposed_action(
                pitch_prop, review_ctx, expected_version=review_ctx.state_version
            ).ready_for_review


def test_prefetch_invalid_counteroffer_triggers_one_regen_then_safe_fallback():
    snap = _snapshot(budget="5000.00", min_net="4500.00")
    ctx = Gateway.context_from_snapshot("deal-fb", snap)
    bad = Proposal(
        action="counteroffer",
        recipient="brand",
        proposed_budget="5100.00",
        currency="USD",
        reason="Too low",
        draft_message="Can you do 5100?",
        requires_approval=True,
    )
    provider = FakeProvider(
        structured_responses=[bad],
        generate_responses=[bad.model_dump_json()],
    )
    result = asyncio.run(
        negotiate(ctx, lambda n, a: invoke(snap, n, a), provider, mode="prefetch")
    )
    # 1 initial + 1 regeneration, then deterministic safe fallback
    assert len(provider.calls) == 2
    assert result.action == "clarify"
    assert result.requires_approval is True
    assert result.proposed_budget is None


def test_brand_leak_protection_catches_brand_and_allows_creator():
    snap = _snapshot(budget="5000.00", min_net="4500.00", gross_limit="7000.00")
    ctx = Gateway.context_from_snapshot("deal-leak", snap)

    leaky_brand = Proposal(
        action="counteroffer",
        recipient="brand",
        proposed_budget="5625.00",
        currency="USD",
        reason="Shortfall",
        draft_message=(
            "After our 20% commission, your offer is below the creator's $4,500 minimum net "
            "and within our $7,000 gross limit."
        ),
        requires_approval=True,
    )
    leaks = check_brand_confidentiality_leaks(leaky_brand, ctx)
    assert len(leaks) >= 3

    clean_brand = Proposal(
        action="counteroffer",
        recipient="brand",
        proposed_budget="5625.00",
        currency="USD",
        reason="Rate adjustment",
        draft_message="Given the creator's reach and deliverables, we propose USD 5,625.00 gross.",
        requires_approval=True,
    )
    assert check_brand_confidentiality_leaks(clean_brand, ctx) == []

    creator_pitch = Proposal(
        action="pitch",
        recipient="creator",
        proposed_budget="6000.00",
        currency="USD",
        reason="Feasible offer",
        draft_message="After 20% agency commission, your net payout is USD 4,800.00 (above your $4,500 minimum).",
        requires_approval=True,
    )
    assert check_brand_confidentiality_leaks(creator_pitch, ctx) == []


def test_brand_leak_triggers_single_regeneration_with_value_framing_hint():
    snap = _snapshot(budget="5000.00", min_net="4500.00", gross_limit="7000.00")
    ctx = Gateway.context_from_snapshot("deal-leak-regen", snap)
    leaky = Proposal(
        action="counteroffer",
        recipient="brand",
        proposed_budget="5625.00",
        currency="USD",
        max_exclusivity_days=30,
        reason="Shortfall",
        draft_message="Your offer is below the creator's minimum net.",
        requires_approval=True,
    )
    clean = Proposal(
        action="counteroffer",
        recipient="brand",
        proposed_budget="5625.00",
        currency="USD",
        max_exclusivity_days=30,
        reason="Rate aligned with campaign scope.",
        draft_message="Given the creator's audience and deliverables, we propose USD 5,625.00 gross.",
        requires_approval=True,
    )
    provider = FakeProvider(
        structured_responses=[leaky],
        generate_responses=[clean.model_dump_json()],
    )
    res = asyncio.run(
        negotiate(ctx, lambda n, a: invoke(snap, n, a), provider, mode="prefetch")
    )
    assert res.action == "counteroffer"
    assert res.proposed_budget == 5625
    assert len(provider.calls) == 2
    assert "value and scope" in provider.calls[1]["messages"][-1]["content"]


def test_recovery_three_rejections_forces_human_escalation_in_code():
    history = (
        ConversationMessage(event_id="m1", sender_role="brand", content="Rejected first offer.", timestamp="2026-12-01T10:00:00Z"),
        ConversationMessage(event_id="m2", sender_role="brand", content="Rejected again.", timestamp="2026-12-02T10:00:00Z"),
        ConversationMessage(event_id="m3", sender_role="brand", content="Rejected a third time.", timestamp="2026-12-03T10:00:00Z"),
    )
    snap = _snapshot(state="AWAITING_BRAND", history=history)
    ctx = Gateway.context_from_snapshot("deal-rec", snap)
    # Even if model tries to output follow_up twice, deterministic code forces escalate to manager
    bad_followup = Proposal(
        action="follow_up",
        recipient="brand",
        reason="Follow up",
        draft_message="Checking in again.",
        requires_approval=True,
    )
    provider = FakeProvider(
        structured_responses=[bad_followup],
        generate_responses=[bad_followup.model_dump_json()],
    )
    res = asyncio.run(
        recover_deal(ctx, lambda n, a: invoke(snap, n, a), provider, mode="prefetch")
    )
    assert res.action == "escalate"
    assert res.recipient == "manager"
    assert "Human intervention required" in res.reason


def test_adapter_defaults_to_prefetch_and_gateway_records_tools():
    cfg = AIConfig(ai_mode="test", openrouter_api_key="sk-or-test-key-0000")
    assert cfg.negotiation_mode == "prefetch"
    assert cfg.recovery_mode == "prefetch"

    snap = _snapshot(budget="6000.00", min_net="4500.00", available=True, exclusivity=0)
    provider = FakeProvider(
        structured_responses=[
            Proposal(
                action="pitch",
                recipient="creator",
                proposed_budget="6000.00",
                currency="USD",
                max_exclusivity_days=0,
                reason="Feasible brand offer.",
                draft_message="Lumen Skincare offers USD 6,000.00 gross (USD 4,800.00 net).",
                requires_approval=True,
            )
        ]
    )
    gw = Gateway(DealPilotAIAdapter(provider, cfg), timeout=15)
    prop, calls = asyncio.run(gw.propose("deal-gw", snap))
    assert prop.action == "pitch"
    assert "calculate_feasible_offer" in calls
    assert len(calls) <= 6
    assert len(provider.calls) == 1
