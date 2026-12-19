"""Tests for recovery_agent stall reasons and repeated-rejection escalation."""

from __future__ import annotations

import asyncio
import json

import pytest
from app.ai.agents.recovery_agent import recover_deal
from app.ai.providers.base import ToolCallRequest, ToolTurn
from app.ai.providers.fake import FakeProvider
from app.tools.readonly import invoke


@pytest.mark.parametrize(
    ("stall_reason", "expected_action", "expected_recipient"),
    [
        ("brand_silent", "follow_up", "brand"),
        ("creator_silent", "follow_up", "creator"),
        ("budget_disagreement", "follow_up", "brand"),
        ("exclusivity_disagreement", "follow_up", "brand"),
        ("deadline_risk", "escalate", "manager"),
        ("repeated_rejection", "escalate", "manager"),
    ],
)
def test_recovery_handles_stall_reasons(
    sample_context, sample_snapshot, stall_reason, expected_action, expected_recipient
):
    def tools(name, arguments):
        return invoke(sample_snapshot, name, arguments)

    payload = {
        "action": expected_action,
        "recipient": expected_recipient,
        "reason": f"Stall diagnosed: {stall_reason}.",
        "draft_message": (
            "Escalating to manager after repeated rejections."
            if expected_action == "escalate"
            else "Checking in on the campaign proposal when you have a moment."
        ),
        "requires_approval": True,
    }
    provider = FakeProvider(
        tool_turns=[
            ToolTurn(
                tool_calls=(
                    ToolCallRequest(id="r1", name="get_waiting_party", arguments={}),
                )
            ),
            ToolTurn(content=json.dumps(payload)),
        ]
    )
    proposal = asyncio.run(recover_deal(sample_context, tools, provider))
    assert proposal.action == expected_action
    assert proposal.recipient == expected_recipient
    assert proposal.requires_approval is True
    assert proposal.proposed_budget is None
