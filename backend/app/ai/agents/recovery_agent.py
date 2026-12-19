"""Stalled-deal recovery agent supporting deterministic prefetch and agentic modes."""

from __future__ import annotations

from typing import Literal

from app.ai.agents.negotiation_agent import (
    ToolCall,
    run_prefetch_proposal,
    run_proposal_loop,
)
from app.ai.config import GATEWAY_MAX_TOOL_CALLS
from app.ai.context_builder import prefetch_recovery_facts
from app.ai.prompts.recovery import (
    RECOVERY_PROMPT_VERSION,
    build_prefetch_recovery_messages,
    build_recovery_messages,
)
from app.ai.providers.base import BaseLLMProvider
from app.schemas.contracts import NegotiationContext, Proposal


async def recover_deal(
    context: NegotiationContext,
    tools: ToolCall,
    provider: BaseLLMProvider,
    *,
    mode: Literal["prefetch", "agentic"] = "agentic",
    max_iterations: int = 4,
    max_tool_calls: int = GATEWAY_MAX_TOOL_CALLS,
) -> Proposal:
    """Diagnose why a deal stalled and return a follow-up or escalation Proposal."""
    if mode == "prefetch":
        facts = await prefetch_recovery_facts(
            context, tools, max_tool_calls=max_tool_calls
        )
        messages = build_prefetch_recovery_messages(context, facts)
        return await run_prefetch_proposal(
            context,
            tools,
            provider,
            facts,
            messages,
            prompt_version=RECOVERY_PROMPT_VERSION,
            max_tool_calls=max_tool_calls,
            recovery=True,
        )

    messages = build_recovery_messages(context)
    return await run_proposal_loop(
        context,
        tools,
        provider,
        messages,
        max_iterations=max_iterations,
        max_tool_calls=max_tool_calls,
        recovery=True,
    )
