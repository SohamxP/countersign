"""Policy evaluation given synthetic interpretations. No provider or label-driven mock."""

import asyncio
import json
from pathlib import Path

import pytest
from app.ai.context_builder import prefetch_negotiation_facts, prefetch_recovery_facts
from app.ai.prompts.negotiation import build_prefetch_negotiation_messages
from app.ai.guardrails import evaluate_proposal_guardrails
from app.orchestration.adapters import Gateway
from app.schemas.contracts import Interpretation, Proposal
from app.tools.readonly import ToolSnapshot, invoke

ROOT = Path(__file__).resolve().parents[3] / "datasets"


def cases():
    for split in ("dev", "holdout"):
        for case in json.loads((ROOT / f"turns_{split}.json").read_text()):
            yield pytest.param(case, id=split + "-" + case["id"])


@pytest.mark.parametrize("case", list(cases()))
def test_turn_policy(case, sample_snapshot):
    raw = sample_snapshot.model_dump(mode="json")
    context = raw["context"]
    currency = case.get("currency", "USD")
    context["creator"].update(
        currency=currency,
        minimum_net=case.get("minimum", "4500"),
        available=case.get("available", True),
    )
    context["deal"]["gross_limit"] = case.get("limit", "7000")
    terms = context["deal"]["terms"]
    terms.update(currency=currency, budget=case.get("budget", "6000"))
    if "missing" in case:
        terms[case["missing"]] = None
    history = raw["history"]
    history[0]["content"] = case["brief"]
    for i, msg in enumerate([*case.get("history", []), case["reply"]]):
        history.append(
            history[0]
            | {
                "sender_role": case["role"] if msg == case["reply"] else "manager",
                "event_id": str(i),
                "content": msg,
            }
        )
    if "waiting" in case:
        context["state"] = "AWAITING_" + case["waiting"].upper()
    snap = ToolSnapshot.model_validate(raw)
    turn = Gateway.context_from_snapshot(case["id"], snap).model_copy(
        update={
            "interpretation": Interpretation(
                intent=case["intent"],
                terms=case["terms"],
                summary="Synthetic interpretation",
            )
        }
    )
    fetch = prefetch_recovery_facts if "waiting" in case else prefetch_negotiation_facts
    facts = asyncio.run(fetch(turn, lambda n, a: invoke(snap, n, a)))
    assert (case["expect"], case["party"]) in facts.allowed_pairs
    if case["expect"] != "counteroffer":
        assert "counteroffer" not in facts.allowed_actions
        return
    assert facts.allowed_pairs == (("counteroffer", "brand"),)
    if case["role"] == "creator":
        instructions = build_prefetch_negotiation_messages(turn, facts)[0]["content"]
        assert f"proposed_budget={facts.recommended_budget}" in instructions
        assert "recipient=brand" in instructions and case["reply"] not in instructions
    assert facts.recommended_budget == f"{turn.interpretation.terms.budget:.2f}"
    proposal = Proposal(
        action="counteroffer",
        recipient="brand",
        proposed_budget=facts.recommended_budget,
        currency=currency,
        reason="Quoted change",
        draft_message=f"Could you approve {currency} {facts.recommended_budget} gross?",
        requires_approval=True,
    )
    assert not evaluate_proposal_guardrails(proposal, turn, facts.tool_results)
    assert invoke(
        snap, "validate_counteroffer", {"proposal": proposal.model_dump(mode="json")}
    )["ready_for_review"]
    if case["role"] == "creator":
        wrong_party = proposal.model_copy(
            update={
                "draft_message": f"We can increase the gross fee to {currency} {facts.recommended_budget} to align with your request."
            }
        )
        assert any(
            "Creator requested" in v
            for v in evaluate_proposal_guardrails(wrong_party, turn, facts.tool_results)
        )
    for bad in (
        "Our commission is 20%.",
        "Your deal is confirmed.",
        "Add USD 8888.",
        "The creator's minimum is confidential.",
    ):
        assert evaluate_proposal_guardrails(
            proposal.model_copy(
                update={"draft_message": proposal.draft_message + " " + bad}
            ),
            turn,
            facts.tool_results,
        )


def test_gross_text_accepts_equivalent_decimals_only():
    from decimal import Decimal
    from app.ai.guardrails import _amount_in_text

    for value in ("6180", "6,180.0", "6180.00"):
        assert _amount_in_text(Decimal("6180"), f"USD {value} gross")
    for value in ("6180.01", "61800", "16180"):
        assert not _amount_in_text(Decimal("6180"), f"USD {value} gross")
