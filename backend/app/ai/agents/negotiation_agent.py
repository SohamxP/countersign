"""Negotiation agent supporting deterministic prefetch (default) and agentic modes."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import Any, Literal

from app.orchestration.diagnostics import note
from app.ai.config import GATEWAY_MAX_TOOL_CALLS
from app.ai.context_builder import ToolFacts, prefetch_negotiation_facts
from app.ai.errors import AIGuardrailViolation, AIOutputInvalid, AIProviderError, AIQuotaExhausted
from app.ai.guardrails import evaluate_proposal_guardrails
from app.ai.prompts.negotiation import (
    ALLOWED_READONLY_TOOLS,
    NEGOTIATION_PROMPT_VERSION,
    READONLY_TOOL_SCHEMAS,
    build_negotiation_messages,
    build_prefetch_negotiation_messages,
)
from app.ai.providers.base import BaseLLMProvider, ToolCallRequest
from app.ai.validation import normalize_money_fields, validate_or_repair
from app.schemas.contracts import NegotiationContext, Proposal

ToolCall = Callable[[str, dict[str, Any]], dict[str, Any]]


def _execute_single_tool(
    tc: ToolCallRequest,
    tools: ToolCall,
    *,
    budget_remaining: int,
) -> tuple[str, dict[str, Any], bool]:
    """Validate and invoke one read-only backend tool safely."""
    if tc.parse_error:
        return (
            tc.name,
            {
                "error": "invalid_tool_arguments",
                "detail": (
                    f"Could not parse arguments as a JSON object: {tc.parse_error}. "
                    "Fix the JSON object and retry."
                ),
            },
            False,
        )
    if tc.name not in ALLOWED_READONLY_TOOLS:
        return (
            tc.name,
            {
                "error": "unsupported_tool",
                "detail": f"Tool '{tc.name}' is not available. Use only provided read-only tools.",
            },
            False,
        )
    if "name" in tc.arguments:
        return (
            tc.name,
            {
                "error": "invalid_tool_arguments",
                "detail": "Do not include 'name' inside the tool arguments object.",
            },
            False,
        )
    if budget_remaining <= 0:
        return (
            tc.name,
            {
                "error": "tool_budget_exhausted",
                "detail": "No tool calls remain. Produce the final Proposal JSON using gathered facts.",
            },
            False,
        )

    normalized_args = normalize_money_fields(tc.arguments)
    try:
        result = tools(tc.name, normalized_args)
    except Exception as exc:
        return (
            tc.name,
            {
                "error": "tool_execution_failed",
                "detail": f"{type(exc).__name__}: {exc}",
            },
            True,
        )
    return tc.name, result, True


async def _run_tool_batch(
    tool_calls: tuple[ToolCallRequest, ...],
    tools: ToolCall,
    *,
    remaining_budget: int,
) -> list[tuple[ToolCallRequest, str, dict[str, Any], bool]]:
    """Run independent read-only tool calls concurrently while honoring call budget."""

    async def invoke_one(
        tc: ToolCallRequest, slot_available: bool
    ) -> tuple[ToolCallRequest, str, dict[str, Any], bool]:
        name, payload, consumed = _execute_single_tool(
            tc, tools, budget_remaining=1 if slot_available else 0
        )
        return tc, name, payload, consumed

    tasks = []
    budget_left = remaining_budget
    for tc in tool_calls:
        can_call = (
            budget_left > 0
            and not tc.parse_error
            and tc.name in ALLOWED_READONLY_TOOLS
            and "name" not in tc.arguments
        )
        if can_call:
            budget_left -= 1
        tasks.append(invoke_one(tc, can_call))

    return await asyncio.gather(*tasks)


async def run_proposal_loop(
    context: NegotiationContext,
    tools: ToolCall,
    provider: BaseLLMProvider,
    base_messages: list[dict[str, Any]],
    *,
    max_iterations: int = 4,
    max_tool_calls: int = GATEWAY_MAX_TOOL_CALLS,
    recovery: bool = False,
) -> Proposal:
    """Preserved agentic tool-calling loop + validation/repair + guardrails."""
    call_cap = min(max_tool_calls, GATEWAY_MAX_TOOL_CALLS)
    messages = [dict(m) for m in base_messages]
    tool_results: dict[str, Any] = {}
    calls_used = 0
    final_raw: str | None = None

    for _ in range(max_iterations):
        turn = await provider.generate_with_tools(messages, READONLY_TOOL_SCHEMAS)
        if not turn.tool_calls:
            final_raw = turn.content or ""
            break

        messages.append(
            {
                "role": "assistant",
                "content": turn.content,
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": (
                                tc.raw_arguments
                                if tc.raw_arguments is not None
                                else json.dumps(tc.arguments)
                            ),
                        },
                    }
                    for tc in turn.tool_calls
                ],
            }
        )

        batch_results = await _run_tool_batch(
            turn.tool_calls, tools, remaining_budget=call_cap - calls_used
        )
        for tc, name, payload, consumed in batch_results:
            if consumed:
                calls_used += 1
            if "error" not in payload:
                tool_results[name] = payload
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": json.dumps(payload, default=str),
                }
            )

        if calls_used >= call_cap:
            break

    if final_raw is None:
        messages.append(
            {
                "role": "user",
                "content": (
                    "Stop calling tools. Using ONLY the context and tool results already gathered, "
                    "return the single final Proposal JSON object now. "
                    "If information is insufficient to make a safe offer, propose action='clarify' "
                    "or action='escalate' to 'manager'. Always set requires_approval=true."
                ),
            }
        )
        final_raw = await provider.generate(messages)

    proposal = await validate_or_repair(final_raw, Proposal, provider, messages)
    violations = evaluate_proposal_guardrails(
        proposal, context, tool_results, recovery=recovery, check_brand_leaks=True
    )
    if violations:
        feedback_messages = list(messages) + [
            {"role": "assistant", "content": proposal.model_dump_json()},
            {
                "role": "user",
                "content": (
                    "Your Proposal violated mandatory safety/policy guardrails:\n- "
                    + "\n- ".join(violations)
                    + "\n\nRegenerate a corrected Proposal JSON object that satisfies ALL "
                    "guardrails and tool bounds. Return ONLY the JSON object."
                ),
            },
        ]
        corrected_raw = await provider.generate(feedback_messages)
        proposal = await validate_or_repair(
            corrected_raw, Proposal, provider, feedback_messages
        )
        remaining = evaluate_proposal_guardrails(
            proposal, context, tool_results, recovery=recovery, check_brand_leaks=True
        )
        if remaining:
            raise AIGuardrailViolation("; ".join(remaining))

    return proposal


def safe_fallback_proposal(
    facts: ToolFacts,
    *,
    recovery: bool,
    reason_detail: str,
) -> Proposal:
    """Return a contract-valid, policy-safe fallback proposal instead of unvalidated output."""
    note("safety_fallback")
    if recovery and facts.requires_human_intervention:
        return Proposal(
            action="escalate",
            recipient="manager",
            requires_approval=True,
            reason=(
                "Human intervention required: 3+ rejections observed in conversation history. "
                f"({reason_detail})"
            ),
            draft_message=(
                "This deal has reached three consecutive rejections and is escalated "
                "for human manager review before any further outreach."
            ),
        )
    if recovery:
        recipient = facts.waiting_party if facts.waiting_party in {"brand", "creator"} else "brand"
        return Proposal(
            action="follow_up",
            recipient=recipient,  # type: ignore[arg-type]
            requires_approval=True,
            reason=f"Safe fallback follow-up after validation issue: {reason_detail}",
            draft_message=(
                "Checking in on our previous message regarding this campaign. "
                "Please let us know if you have any questions or updates."
            ),
        )
    if "clarify" in facts.allowed_actions:
        clarify_pairs = [r for a, r in facts.allowed_pairs if a == "clarify"]
        recipient = clarify_pairs[0] if clarify_pairs else "brand"
        return Proposal(
            action="clarify",
            recipient=recipient,  # type: ignore[arg-type]
            requires_approval=True,
            reason=f"Safe fallback clarification after validation issue: {reason_detail}",
            draft_message=(
                "Could you please confirm the open campaign terms and availability "
                "so we can proceed with next steps?"
            ),
        )
    return Proposal(
        action="escalate",
        recipient="manager",
        requires_approval=True,
        reason=f"Safe fallback escalation after validation issue: {reason_detail}",
        draft_message="Proposal requires manager review before sending external outreach.",
    )


async def _single_structured_proposal(
    provider: BaseLLMProvider,
    messages: list[dict[str, Any]],
    *,
    prompt_version: str,
) -> Proposal:
    try:
        raw_or_model = await provider.generate_structured(
            messages,
            Proposal,
            max_tokens=1024,
            prompt_version=prompt_version,
        )
        return await validate_or_repair(raw_or_model, Proposal, provider, messages)
    except (AIQuotaExhausted, AIProviderError, AIOutputInvalid):
        raise
    except Exception as exc:
        return await validate_or_repair(str(exc), Proposal, provider, messages)


async def _verify_proposal(
    proposal: Proposal,
    context: NegotiationContext,
    facts: ToolFacts,
    tools: ToolCall,
    *,
    calls_used: int,
    max_tool_calls: int,
    recovery: bool,
) -> tuple[list[str], int, dict[str, Any]]:
    note(f"proposal={proposal.action}/{proposal.recipient}")
    tool_results = dict(facts.tool_results)
    violations = evaluate_proposal_guardrails(
        proposal,
        context,
        tool_results,
        recovery=recovery,
        allowed_actions=facts.allowed_actions,
        requires_human_intervention=facts.requires_human_intervention,
    )
    if (proposal.action, proposal.recipient) not in facts.allowed_pairs:
        violations.append("Wrong action/recipient for this turn")
    if proposal.action == "counteroffer" and calls_used >= min(
        max_tool_calls, GATEWAY_MAX_TOOL_CALLS
    ):
        violations.append("No remaining validation budget")
    if (
        not violations
        and proposal.action == "counteroffer"
        and calls_used < min(max_tool_calls, GATEWAY_MAX_TOOL_CALLS)
    ):
        try:
            val_res = await asyncio.to_thread(
                tools,
                "validate_counteroffer",
                {"proposal": proposal.model_dump(mode="json")},
            )
            calls_used += 1
            tool_results["validate_counteroffer"] = val_res
            if val_res.get("ready_for_review") is not True:
                blockers = val_res.get("blockers") or ["not_ready_for_review"]
                violations.append(
                    "validate_counteroffer blockers: " + ", ".join(map(str, blockers))
                )
        except Exception:
            calls_used += 1
            violations.append("validate_counteroffer failed")

    if violations:
        codes = {
            "Wrong ": "turn_pair",
            "Counteroffer ": "requested_amount",
            "Pitch ": "pitch_budget",
            "Brand ": "pitch_origin",
            "Creator requested ": "counter_origin",
            "Use ": "draft_amount",
            "Currency ": "currency",
            "Quote ": "draft_currency_or_amount",
            "Exclusivity ": "exclusivity",
            "action ": "action",
            "proposed_budget ": "budget",
            "validate_counteroffer ": "policy",
            "brand-facing ": "confidentiality",
        }
        reasons = {
            next(
                (code for prefix, code in codes.items() if v.startswith(prefix)),
                "guardrail",
            )
            for v in violations
        }
        note("blocked=" + ",".join(sorted(reasons)))
    return violations, calls_used, tool_results


async def run_prefetch_proposal(
    context: NegotiationContext,
    tools: ToolCall,
    provider: BaseLLMProvider,
    facts: ToolFacts,
    messages: list[dict[str, Any]],
    *,
    prompt_version: str,
    max_tool_calls: int = GATEWAY_MAX_TOOL_CALLS,
    recovery: bool = False,
) -> Proposal:
    """Single-call prefetch proposal generation + backend verify + 1 regen + safe fallback."""
    calls_used = facts.calls_used
    try:
        proposal = await _single_structured_proposal(
            provider, messages, prompt_version=prompt_version
        )
    except AIOutputInvalid:
        return safe_fallback_proposal(facts, recovery=recovery, reason_detail="invalid output")

    violations, calls_used, _ = await _verify_proposal(
        proposal,
        context,
        facts,
        tools,
        calls_used=calls_used,
        max_tool_calls=max_tool_calls,
        recovery=recovery,
    )
    if not violations:
        return proposal

    feedback_messages = list(messages) + [
        {"role": "assistant", "content": proposal.model_dump_json()},
        {
            "role": "user",
            "content": (
                "Your Proposal failed verification or safety guardrails:\n- "
                + "\n- ".join(violations)
                + f"\nAllowed actions: {list(facts.allowed_actions)}. "
                + f"Allowed (action, recipient): {[list(p) for p in facts.allowed_pairs]}.\n"
                + (
                    "For brand-facing drafts, justify the rate using creator value and scope "
                    "(e.g. 'Given the creator's audience and deliverables, we propose USD ... gross.') "
                    "— NEVER mention 'minimum', 'floor', 'commission', or 'gross limit'.\n"
                    if any("brand-facing draft discloses" in v for v in violations)
                    else ""
                )
                + "Regenerate a single corrected Proposal JSON object that fixes ALL issues. "
                "Return ONLY the JSON object."
            ),
        },
    ]
    try:
        corrected_raw = await provider.generate(
            feedback_messages,
            max_tokens=1024,
            prompt_version=prompt_version,
        )
        proposal2 = await validate_or_repair(
            corrected_raw, Proposal, provider, feedback_messages
        )
    except AIOutputInvalid:
        return safe_fallback_proposal(facts, recovery=recovery, reason_detail="invalid output")

    remaining, _, _ = await _verify_proposal(
        proposal2,
        context,
        facts,
        tools,
        calls_used=calls_used,
        max_tool_calls=max_tool_calls,
        recovery=recovery,
    )
    if remaining:
        return safe_fallback_proposal(
            facts, recovery=recovery, reason_detail="proposal rejected by guardrails"
        )
    return proposal2


async def negotiate(
    context: NegotiationContext,
    tools: ToolCall,
    provider: BaseLLMProvider,
    *,
    mode: Literal["prefetch", "agentic"] = "agentic",
    max_iterations: int = 4,
    max_tool_calls: int = GATEWAY_MAX_TOOL_CALLS,
) -> Proposal:
    """Run negotiation strategist in prefetch (1-call) or preserved agentic mode."""
    if mode == "prefetch":
        facts = await prefetch_negotiation_facts(
            context, tools, max_tool_calls=max_tool_calls
        )
        messages = build_prefetch_negotiation_messages(context, facts)
        return await run_prefetch_proposal(
            context,
            tools,
            provider,
            facts,
            messages,
            prompt_version=NEGOTIATION_PROMPT_VERSION,
            max_tool_calls=max_tool_calls,
            recovery=False,
        )

    messages = build_negotiation_messages(context)
    return await run_proposal_loop(
        context,
        tools,
        provider,
        messages,
        max_iterations=max_iterations,
        max_tool_calls=max_tool_calls,
        recovery=False,
    )
