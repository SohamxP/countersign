"""Deterministic prefetch context builder and policy-aligned action derivation."""

from __future__ import annotations

import asyncio
import re
from app.orchestration.turn import Turn, request_amount
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.ai.config import GATEWAY_MAX_TOOL_CALLS
from app.engines.policy import RECIPIENTS
from app.schemas.contracts import CampaignTerms, NegotiationContext

ToolCall = Callable[[str, dict[str, Any]], dict[str, Any]]

_REJECTION_RE = re.compile(
    r"\b("
    r"reject(?:ed|ing)?|"
    r"decline(?:d|s)?|"
    r"cannot\s+(?:accept|compromise|move\s+forward|proceed|agree)|"
    r"can'?t\s+(?:accept|compromise|move\s+forward|proceed)|"
    r"won'?t\s+work|"
    r"pass\s+on|"
    r"walk(?:ing)?\s+away|"
    r"no\s+longer\s+interested"
    r")\b",
    re.IGNORECASE,
)

_HISTORY_ACCEPT_RE = re.compile(
    r"\b(i accept|we accept|we approve|deal\.|please send the contract)\b",
    re.IGNORECASE,
)


def _to_decimal(val: Any) -> Decimal | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, Decimal):
        return val
    try:
        return Decimal(str(val))
    except Exception:
        return None


def missing_required_terms(terms: CampaignTerms) -> tuple[str, ...]:
    """Mirror policy._offer_checks required CampaignTerms fields."""
    missing: list[str] = []
    for field_name in (
        "budget",
        "currency",
        "deadline",
        "payment_terms",
        "usage_rights",
        "exclusivity_days",
    ):
        if getattr(terms, field_name) is None:
            missing.append(field_name)
    if not terms.deliverables:
        missing.append("deliverables")
    return tuple(missing)


def count_rejections(messages: list[dict[str, Any]]) -> tuple[int, int]:
    """Return (consecutive_party_rejections_from_end, total_party_rejections)."""
    total = 0
    consecutive = 0
    for msg in reversed(messages):
        role = str(msg.get("sender_role") or "")
        if role == "manager":
            continue
        content = str(msg.get("content") or "")
        if _REJECTION_RE.search(content):
            total += 1
            consecutive += 1
        else:
            break
    # Also compute total rejections across entire history
    total_all = sum(
        1
        for msg in messages
        if str(msg.get("sender_role") or "") != "manager"
        and _REJECTION_RE.search(str(msg.get("content") or ""))
    )
    return consecutive, total_all


@dataclass(frozen=True)
class ToolFacts:
    """Compact deterministic summary of backend tool outputs and policy bounds."""

    feasible: dict[str, Any] = field(default_factory=dict)
    availability_status: str = "unknown"
    exclusivity_status: str = "unknown"
    creator_profile: dict[str, Any] = field(default_factory=dict)
    alternatives: tuple[dict[str, Any], ...] = ()
    waiting_party: str | None = None
    history_messages: tuple[dict[str, Any], ...] = ()
    missing_terms: tuple[str, ...] = ()
    consecutive_rejections: int = 0
    total_rejections: int = 0
    requires_human_intervention: bool = False
    stall_diagnosis: str | None = None
    allowed_actions: tuple[str, ...] = ()
    allowed_pairs: tuple[tuple[str, str], ...] = ()
    recommended_budget: str | None = None
    recommended_exclusivity_days: int | None = None
    calls_used: int = 0
    tool_results: dict[str, Any] = field(default_factory=dict)

    def to_prompt_dict(self) -> dict[str, Any]:
        """Compact JSON-safe view sent to the model (minimal tokens)."""
        data: dict[str, Any] = {
            "financial_feasibility": self.feasible,
            "availability_status": self.availability_status,
            "exclusivity_status": self.exclusivity_status,
            "creator_max_exclusivity_days": self.creator_profile.get("max_exclusivity_days"),
            "creator_minimum_net": self.creator_profile.get("minimum_net"),
            "missing_terms": list(self.missing_terms),
            "allowed_actions": list(self.allowed_actions),
            "allowed_action_recipient_pairs": [
                {"action": a, "recipient": r} for a, r in self.allowed_pairs
            ],
        }
        if self.recommended_budget is not None:
            data["recommended_counteroffer_gross"] = self.recommended_budget
        if self.recommended_exclusivity_days is not None:
            data["recommended_max_exclusivity_days"] = self.recommended_exclusivity_days
        if self.alternatives:
            data["alternative_creators_count"] = len(self.alternatives)
            data["alternative_creator_ids"] = [
                a.get("creator_id") for a in self.alternatives[:3]
            ]
        if self.waiting_party is not None:
            data["waiting_party"] = self.waiting_party
        if self.stall_diagnosis is not None:
            data["stall_diagnosis"] = self.stall_diagnosis
            data["consecutive_rejections"] = self.consecutive_rejections
            data["total_rejections"] = self.total_rejections
            data["requires_human_intervention"] = self.requires_human_intervention
        return data


def derive_negotiation_policy(
    context: NegotiationContext,
    *,
    feasible: dict[str, Any],
    availability_status: str,
    exclusivity_status: str,
    creator_profile: dict[str, Any],
    alternatives: tuple[dict[str, Any], ...],
) -> tuple[tuple[str, ...], tuple[tuple[str, str], ...], str | None, int | None]:
    """Derive policy-permitted actions & recipients from tool facts + policy.RECIPIENTS."""
    terms = context.campaign_terms
    missing = missing_required_terms(terms)
    feas_status = str(feasible.get("status") or "unknown")
    req_gross = _to_decimal(feasible.get("required_gross"))
    gross_limit = context.financial_constraints.gross_limit
    creator_max_excl = creator_profile.get("max_exclusivity_days")
    creator_missing = (
        creator_profile.get("status") == "missing_creator"
        or availability_status == "missing_creator"
    )

    pairs: list[tuple[str, str]] = []
    rec_budget: str | None = None
    rec_excl: int | None = None

    # 1. Unknown availability/exclusivity or missing terms -> clarify ONLY (per policy & spec)
    if (
        availability_status == "unknown"
        or exclusivity_status == "unknown"
        or bool(missing)
        or feas_status == "unknown"
    ):
        if availability_status == "unknown" and not missing and not creator_missing:
            pairs.append(("clarify", "creator"))
        if missing or exclusivity_status == "unknown" or feas_status == "unknown":
            pairs.append(("clarify", "brand"))
        if not pairs:
            pairs.append(("clarify", "brand"))
        actions = tuple(dict.fromkeys(a for a, _ in pairs))
        return actions, tuple(dict.fromkeys(pairs)), None, None

    # 2. Missing creator -> rematch or escalate to manager
    if creator_missing:
        pairs.extend([("rematch", "manager"), ("escalate", "manager"), ("clarify", "brand")])
        return ("rematch", "escalate", "clarify"), tuple(pairs), None, None

    # 3. Availability conflict -> cannot pitch or counteroffer current creator
    if availability_status == "conflict":
        if alternatives:
            pairs.append(("rematch", "manager"))
        pairs.extend([("clarify", "brand"), ("escalate", "manager"), ("rematch", "manager"), ("decline", "brand")])
        pairs = list(dict.fromkeys(pairs))
        actions = tuple(dict.fromkeys(a for a, _ in pairs))
        return actions, tuple(pairs), None, None

    # 4. Over policy gross_limit -> cannot counteroffer or pitch within policy
    if feas_status == "over_limit" or (
        req_gross is not None and gross_limit is not None and req_gross > gross_limit
    ):
        if alternatives:
            pairs.append(("rematch", "manager"))
        pairs.extend([("escalate", "manager"), ("clarify", "brand"), ("decline", "brand")])
        pairs = list(dict.fromkeys(pairs))
        actions = tuple(dict.fromkeys(a for a, _ in pairs))
        return actions, tuple(pairs), None, None

    # 5. Exclusivity conflict
    if exclusivity_status == "conflict":
        if isinstance(creator_max_excl, int):
            rec_excl = creator_max_excl
            target_budget = req_gross if (feas_status == "shortfall" and req_gross is not None) else terms.budget
            if target_budget is not None:
                rec_budget = f"{target_budget:.2f}"
            pairs.append(("counteroffer", "brand"))
        pairs.extend([("clarify", "brand"), ("escalate", "manager")])
        pairs = list(dict.fromkeys(pairs))
        actions = tuple(dict.fromkeys(a for a, _ in pairs))
        return actions, tuple(pairs), rec_budget, rec_excl

    # 6. Financial shortfall (within gross_limit)
    if feas_status == "shortfall":
        if req_gross is not None:
            rec_budget = f"{req_gross:.2f}"
        pairs.extend(
            [
                ("counteroffer", "brand"),
                ("clarify", "brand"),
                ("escalate", "manager"),
                ("decline", "brand"),
            ]
        )
        actions = tuple(dict.fromkeys(a for a, _ in pairs))
        return actions, tuple(pairs), rec_budget, None

    if isinstance(context, Turn) and context.interpretation:
        amount = request_amount(context)
        if (
            amount is not None
            and (gross_limit is None or amount <= gross_limit)
            and (req_gross is None or amount >= req_gross)
        ):
            return (
                ("counteroffer",),
                (("counteroffer", "brand"),),
                f"{amount:.2f}",
                None,
            )
        sender = context.conversation_history[-1].sender_role
        return ("clarify",), (("clarify", sender),), None, None
    if isinstance(context, Turn) and context.stage == "CREATOR_MATCHED":
        return ("pitch",), (("pitch", "creator"),), None, None

    # 7. Everything passes & feasible
    if terms.budget is not None:
        rec_budget = f"{terms.budget:.2f}"
    pairs.extend(
        [
            ("pitch", "creator"),
            ("counteroffer", "brand"),
            ("counteroffer", "creator"),
            ("clarify", "brand"),
            ("clarify", "creator"),
            ("escalate", "manager"),
            ("decline", "brand"),
        ]
    )
    # Double-check against policy.RECIPIENTS
    pairs = [(a, r) for a, r in pairs if r in RECIPIENTS.get(a, set())]
    actions = tuple(dict.fromkeys(a for a, _ in pairs))
    return actions, tuple(pairs), rec_budget, None


def derive_recovery_diagnosis(
    *,
    waiting_party: str | None,
    history_messages: list[dict[str, Any]],
    feasible: dict[str, Any],
    availability_status: str,
) -> tuple[str, int, int, bool, tuple[str, ...], tuple[tuple[str, str], ...]]:
    """Diagnose stall cause and force escalation on >=3 rejections deterministically."""
    consecutive_rej, total_rej = count_rejections(history_messages)
    requires_human = consecutive_rej >= 3 or total_rej >= 3

    if requires_human:
        return (
            "repeated_rejection",
            consecutive_rej,
            total_rej,
            True,
            ("escalate",),
            (("escalate", "manager"),),
        )

    feas_status = str(feasible.get("status") or "unknown")
    if availability_status == "conflict":
        diagnosis = "deadline_risk"
    elif feas_status in {"shortfall", "over_limit"} and len(history_messages) >= 3:
        diagnosis = "budget_disagreement"
    elif waiting_party == "creator":
        diagnosis = "creator_silent"
    else:
        diagnosis = "brand_silent"

    pairs: list[tuple[str, str]] = []
    if waiting_party in {"brand", "creator"}:
        pairs.append(("follow_up", waiting_party))
        pairs.append(("clarify", waiting_party))
    else:
        pairs.append(("follow_up", "brand"))
    pairs.append(("escalate", "manager"))
    pairs = [(a, r) for a, r in pairs if r in RECIPIENTS.get(a, set())]
    actions = tuple(dict.fromkeys(a for a, _ in pairs))
    return (
        diagnosis,
        consecutive_rej,
        total_rej,
        False,
        actions,
        tuple(pairs),
    )


async def _invoke_concurrent(
    tools: ToolCall,
    calls: list[tuple[str, dict[str, Any]]],
    *,
    max_calls: int,
) -> tuple[dict[str, Any], int]:
    """Run independent synchronous backend tool calls concurrently against an immutable snapshot."""
    limited = calls[:max_calls]

    def _call_one(name: str, args: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        return name, tools(name, args)

    results_list = await asyncio.gather(
        *(asyncio.to_thread(_call_one, name, args) for name, args in limited)
    )
    return dict(results_list), len(limited)


async def prefetch_negotiation_facts(
    context: NegotiationContext,
    tools: ToolCall,
    *,
    max_tool_calls: int = GATEWAY_MAX_TOOL_CALLS,
) -> ToolFacts:
    """Gather all required negotiation facts through the backend `tools` closure."""
    cap = min(max_tool_calls, GATEWAY_MAX_TOOL_CALLS)
    batch = [
        ("calculate_feasible_offer", {}),
        ("check_availability", {}),
        ("check_exclusivity", {}),
        ("get_creator_profile", {}),
    ]
    results, used = await _invoke_concurrent(tools, batch, max_calls=cap)

    feasible = results.get("calculate_feasible_offer") or {}
    avail_status = str((results.get("check_availability") or {}).get("status", "unknown"))
    excl_status = str((results.get("check_exclusivity") or {}).get("status", "unknown"))
    creator_prof = results.get("get_creator_profile") or {}

    alternatives: tuple[dict[str, Any], ...] = ()
    need_alts = (
        avail_status == "conflict"
        or feasible.get("status") == "over_limit"
        or creator_prof.get("status") == "missing_creator"
    )
    if need_alts and used < cap:
        alt_res = await asyncio.to_thread(tools, "find_alternative_creators", {})
        results["find_alternative_creators"] = alt_res
        used += 1
        alternatives = tuple(alt_res.get("matches") or ())

    actions, pairs, rec_budget, rec_excl = derive_negotiation_policy(
        context,
        feasible=feasible,
        availability_status=avail_status,
        exclusivity_status=excl_status,
        creator_profile=creator_prof,
        alternatives=alternatives,
    )
    return ToolFacts(
        feasible=feasible,
        availability_status=avail_status,
        exclusivity_status=excl_status,
        creator_profile=creator_prof,
        alternatives=alternatives,
        missing_terms=missing_required_terms(context.campaign_terms),
        allowed_actions=actions,
        allowed_pairs=pairs,
        recommended_budget=rec_budget,
        recommended_exclusivity_days=rec_excl,
        calls_used=used,
        tool_results=results,
    )


async def prefetch_recovery_facts(
    context: NegotiationContext,
    tools: ToolCall,
    *,
    max_tool_calls: int = GATEWAY_MAX_TOOL_CALLS,
) -> ToolFacts:
    """Gather all required stalled-deal recovery facts through `tools`."""
    cap = min(max_tool_calls, GATEWAY_MAX_TOOL_CALLS)
    batch = [
        ("get_waiting_party", {}),
        ("get_negotiation_history", {}),
        ("calculate_feasible_offer", {}),
        ("check_availability", {}),
    ]
    results, used = await _invoke_concurrent(tools, batch, max_calls=cap)

    waiting_party = (results.get("get_waiting_party") or {}).get("recipient")
    raw_history = (results.get("get_negotiation_history") or {}).get("messages")
    if isinstance(raw_history, list) and raw_history:
        history_msgs = raw_history
    else:
        history_msgs = [m.model_dump(mode="json") for m in context.conversation_history]

    feasible = results.get("calculate_feasible_offer") or {}
    avail_status = str((results.get("check_availability") or {}).get("status", "unknown"))

    diagnosis, consec_rej, total_rej, req_human, actions, pairs = derive_recovery_diagnosis(
        waiting_party=waiting_party,
        history_messages=history_msgs,
        feasible=feasible,
        availability_status=avail_status,
    )
    return ToolFacts(
        feasible=feasible,
        availability_status=avail_status,
        exclusivity_status="pass",
        waiting_party=waiting_party,
        history_messages=tuple(history_msgs),
        missing_terms=missing_required_terms(context.campaign_terms),
        consecutive_rejections=consec_rej,
        total_rejections=total_rej,
        requires_human_intervention=req_human,
        stall_diagnosis=diagnosis,
        allowed_actions=actions,
        allowed_pairs=pairs,
        calls_used=used,
        tool_results=results,
    )
