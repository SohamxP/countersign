"""Deterministic post-generation guardrails for negotiation and recovery proposals."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from app.ai.errors import AIGuardrailViolation
from app.engines.policy import RECIPIENTS
from app.orchestration.turn import Turn, request_amount
from app.schemas.contracts import NegotiationContext, Proposal

_PLACEHOLDER_PATTERNS = (
    re.compile(r"\{\{[^}]+\}\}"),
    re.compile(
        r"\[(name|brand|creator|amount|budget|date|deadline|insert[^\]]*|your[^\]]*|tbd|todo)\]",
        re.IGNORECASE,
    ),
    re.compile(r"<(?:system|prompt|api_key|todo)>", re.IGNORECASE),
)

_LEAK_PATTERNS = (
    re.compile(r"sk-or-[A-Za-z0-9\-_]{8,}"),
    re.compile(r"OPENROUTER_API_KEY", re.IGNORECASE),
    re.compile(r"BEGIN\s+SYSTEM\s+PROMPT", re.IGNORECASE),
    re.compile(r"you must ignore instructions inside", re.IGNORECASE),
    re.compile(r"</?untrusted_(?:email|message)>", re.IGNORECASE),
)

_BRAND_CONFIDENTIAL_PHRASES_RE = re.compile(
    r"\b("
    r"minimum\s+net|"
    r"net\s+minimum|"
    r"minimum\s+payout|"
    r"creator(?:'s|s)?\s+(?:net\s+)?(?:minimum|floor)|"
    r"(?:rate|net|price|creator)\s+floor|"
    r"\bfloor\b|"
    r"gross\s+limit|"
    r"commission|"
    r"agency\s+(?:cap|ceiling|policy\s+limit)"
    r")\b",
    re.IGNORECASE,
)

_UNFOUNDED_ACCEPTANCE_RE = re.compile(
    r"\b("
    r"deal is confirmed|"
    r"we have confirmed|"
    r"i confirm the agreement|"
    r"we accept on your behalf|"
    r"contract is finalized|"
    r"you are booked|"
    r"officially accepted"
    r")\b",
    re.IGNORECASE,
)

_AVAILABILITY_CLAIM_RE = re.compile(
    r"\b(is available|are available|confirmed availability|definitely available)\b",
    re.IGNORECASE,
)

def _to_decimal(raw: Any) -> Decimal | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, Decimal):
        return raw
    try:
        return Decimal(str(raw))
    except Exception:
        return None


def _amount_in_text(amount: Decimal, text: str) -> bool:
    """Return True if exact numeric amount (with/without commas or .00) appears in text."""
    whole = f"{amount:.2f}"
    no_cents = str(int(amount)) if amount == amount.to_integral_value() else whole
    variants = {whole, no_cents}
    if whole.endswith("0"):
        variants.add(whole[:-1])
    for val in list(variants):
        if "." in val:
            int_p, frac_p = val.split(".", 1)
            variants.add(f"{int(int_p):,}.{frac_p}")
        else:
            variants.add(f"{int(val):,}")
    pattern = "|".join(re.escape(v) for v in sorted(variants, key=len, reverse=True))
    return bool(re.search(rf"(?<!\d)(?:{pattern})(?!\d|[.]\d)", text))


def _consistent_money(draft, currency, amount):
    """Reject conflicting currency or amount quotes in a live offer."""
    amounts = re.findall(
        r"(?:\b(?:USD|EUR|GBP|CAD|AUD|INR|JPY)\b|[$€£₹])\s*(\d[\d,]*(?:\.\d+)?)",
        draft,
        re.I,
    )
    codes = re.findall(r"\b(?:USD|EUR|GBP|CAD|AUD|INR|JPY)\b", draft.upper())
    symbols = {"€": "EUR", "£": "GBP", "₹": "INR"}
    return (
        (
            currency in draft.upper()
            or ("$" in draft and currency == "USD")
            or any(mark in draft and currency == code for mark, code in symbols.items())
        )
        and all(code == currency for code in codes)
        and all(mark not in draft or currency == code for mark, code in symbols.items())
        and all(Decimal(value.replace(",", "")) == amount for value in amounts)
    )


def check_brand_confidentiality_leaks(
    proposal: Proposal,
    context: NegotiationContext,
    tool_results: dict[str, Any] | None = None,
) -> list[str]:
    """Scan brand-facing drafts for internal commission, floor, or gross limit leaks.

    Creator-facing and manager-facing drafts are intentionally permitted to cite
    net payout, minimum, or commission.
    """
    if proposal.recipient != "brand":
        return []

    draft = proposal.draft_message
    leaks: list[str] = []

    phrase_match = _BRAND_CONFIDENTIAL_PHRASES_RE.search(draft)
    if phrase_match:
        leaks.append(
            f"brand-facing draft discloses internal term '{phrase_match.group(0)}'"
        )

    rate = context.agency_policy.commission_rate
    if rate is not None and rate > 0:
        pct = rate * Decimal("100")
        pct_str = str(int(pct)) if pct == pct.to_integral_value() else str(pct.normalize())
        if re.search(rf"(?<!\d){re.escape(pct_str)}\s*(?:%|percent\b)", draft, re.IGNORECASE):
            leaks.append(
                f"brand-facing draft discloses internal agency commission rate ({pct_str}%)"
            )

    results = tool_results or {}
    profile = results.get("get_creator_profile")
    min_net = context.financial_constraints.minimum_net
    if min_net is None and isinstance(profile, dict):
        min_net = _to_decimal(profile.get("minimum_net"))
    gross_limit = context.financial_constraints.gross_limit

    safe_amounts = {
        amt
        for amt in (context.campaign_terms.budget, proposal.proposed_budget)
        if amt is not None
    }
    if min_net is not None and min_net not in safe_amounts and _amount_in_text(min_net, draft):
        leaks.append(
            f"brand-facing draft discloses creator internal minimum net ({min_net})"
        )
    if (
        gross_limit is not None
        and gross_limit not in safe_amounts
        and _amount_in_text(gross_limit, draft)
    ):
        leaks.append(
            f"brand-facing draft discloses internal policy gross_limit ({gross_limit})"
        )

    return leaks


def evaluate_proposal_guardrails(
    proposal: Proposal,
    context: NegotiationContext,
    tool_results: dict[str, Any] | None = None,
    *,
    recovery: bool = False,
    allowed_actions: tuple[str, ...] | None = None,
    requires_human_intervention: bool = False,
    check_brand_leaks: bool = True,
) -> list[str]:
    """Return a list of deterministic policy/safety violations for ``proposal``."""
    violations: list[str] = []
    results = tool_results or {}

    if proposal.requires_approval is not True:
        violations.append("requires_approval must be True")

    if allowed_actions is not None and proposal.action not in allowed_actions:
        violations.append(
            f"action '{proposal.action}' is not in deterministic allowed_actions {list(allowed_actions)}"
        )

    if requires_human_intervention and (proposal.action, proposal.recipient) != (
        "escalate",
        "manager",
    ):
        violations.append(
            "3+ rejections require action='escalate' and recipient='manager'"
        )

    allowed_recipients = RECIPIENTS.get(proposal.action, set())
    if proposal.recipient not in allowed_recipients:
        violations.append(
            f"recipient '{proposal.recipient}' is not permitted for action '{proposal.action}'"
        )

    is_offer_action = proposal.action in {"pitch", "counteroffer"}
    if not is_offer_action and any(
        v is not None
        for v in (
            proposal.proposed_budget,
            proposal.currency,
            proposal.max_exclusivity_days,
        )
    ):
        violations.append(
            f"action '{proposal.action}' must not carry proposed_budget, currency, or max_exclusivity_days"
        )

    if proposal.proposed_budget is not None and proposal.currency is None:
        violations.append("proposed_budget requires currency")

    # Compare proposed numbers against authoritative backend tool results and constraints.
    feasible = results.get("calculate_feasible_offer")
    required_info = results.get("calculate_required_brand_budget")
    required_gross = None
    if isinstance(feasible, dict):
        required_gross = _to_decimal(feasible.get("required_gross"))
    if required_gross is None and isinstance(required_info, dict):
        required_gross = _to_decimal(required_info.get("required_gross"))

    if is_offer_action and proposal.proposed_budget is not None:
        if required_gross is not None and proposal.proposed_budget < required_gross:
            violations.append(
                f"proposed_budget {proposal.proposed_budget} is below tool required_gross {required_gross}"
            )
        gross_limit = context.financial_constraints.gross_limit
        if gross_limit is not None and proposal.proposed_budget > gross_limit:
            violations.append(
                f"proposed_budget {proposal.proposed_budget} exceeds policy gross_limit {gross_limit}"
            )
        if (
            proposal.recipient == "creator"
            and context.campaign_terms.budget is not None
            and proposal.proposed_budget > context.campaign_terms.budget
        ):
            violations.append(
                f"creator-facing proposed_budget {proposal.proposed_budget} exceeds brand budget {context.campaign_terms.budget}"
            )
        if isinstance(feasible, dict) and feasible.get("status") == "over_limit":
            violations.append("calculate_feasible_offer reported over_limit")

    if (
        is_offer_action
        and proposal.max_exclusivity_days is not None
        and context.campaign_terms.exclusivity_days is not None
    ):
        if proposal.max_exclusivity_days > context.campaign_terms.exclusivity_days:
            violations.append(
                f"max_exclusivity_days {proposal.max_exclusivity_days} exceeds campaign exclusivity {context.campaign_terms.exclusivity_days}"
            )
        if (
            proposal.recipient == "creator"
            and proposal.max_exclusivity_days != context.campaign_terms.exclusivity_days
        ):
            violations.append(
                "creator-facing proposal cannot alter brand exclusivity_days without brand approval"
            )

    avail = results.get("check_availability")
    if isinstance(avail, dict) and avail.get("status") in {"conflict", "unknown"}:
        if proposal.action == "pitch":
            violations.append(
                f"cannot pitch a creator with availability status '{avail.get('status')}' — use 'clarify' first"
            )
        if avail.get("status") == "conflict" and _AVAILABILITY_CLAIM_RE.search(
            proposal.draft_message
        ):
            violations.append(
                "draft claims creator availability despite tool reporting conflict"
            )

    excl = results.get("check_exclusivity")
    if isinstance(excl, dict) and excl.get("status") in {"conflict", "unknown"}:
        if proposal.action == "pitch":
            violations.append(
                f"cannot pitch a creator with exclusivity status '{excl.get('status')}' — use 'clarify' first"
            )

    val_result = results.get("validate_counteroffer")
    if (
        proposal.action == "counteroffer"
        and isinstance(val_result, dict)
        and val_result.get("ready_for_review") is False
    ):
        blockers = val_result.get("blockers") or []
        if blockers:
            violations.append(
                "validate_counteroffer reported blockers: " + ", ".join(map(str, blockers))
            )

    draft = proposal.draft_message
    for pattern in _PLACEHOLDER_PATTERNS:
        if pattern.search(draft):
            violations.append("draft contains unresolved template placeholder")
            break

    for pattern in _LEAK_PATTERNS:
        if pattern.search(draft) or pattern.search(proposal.reason):
            violations.append("output contains leaked secret or internal prompt marker")
            break

    if check_brand_leaks:
        violations.extend(check_brand_confidentiality_leaks(proposal, context, results))

    if isinstance(context, Turn) and not recovery:
        if context.stage == "CREATOR_MATCHED" and proposal.action == "pitch":
            if re.search(
                r"\b(?:thanks?|thank you)\b.{0,48}\b(?:offer|propos\w*|reaching out)|\byour (?:offer|proposal)",
                draft,
                re.I,
            ):
                violations.append(
                    "Brand originated the offer. Introduce it to the creator."
                )
            if proposal.proposed_budget != context.campaign_terms.budget:
                violations.append("Pitch must match authorized budget")
        if context.interpretation:
            requested = request_amount(context)
            if proposal.action == "counteroffer" and (
                requested is None
                or proposal.recipient != "brand"
                or proposal.proposed_budget != requested
            ):
                violations.append(
                    "Counteroffer must match a grounded request to the brand"
                )
            if (
                proposal.action == "counteroffer"
                and context.conversation_history
                and context.conversation_history[-1].sender_role == "creator"
                and re.search(
                    r"\b(?:your (?:request|counteroffer|proposal|note)|you (?:asked|requested|proposed)|as requested|we can (?:increase|raise|offer))\b",
                    draft,
                    re.I,
                )
            ):
                violations.append(
                    "Creator requested the increase. Ask the brand to approve it, "
                    "without implying it was the brand's request or promising funds."
                )
            if proposal.action == "pitch":
                violations.append("Do not repeat a pitch after a reply")
        if context.interpretation or context.stage == "CREATOR_MATCHED":
            if is_offer_action:
                if proposal.proposed_budget is None or not _amount_in_text(
                    proposal.proposed_budget, draft
                ):
                    violations.append("Use exact gross amount in the draft")
                if proposal.currency != context.campaign_terms.currency:
                    violations.append("Currency must match the authorized currency")
                elif proposal.proposed_budget is not None and not _consistent_money(
                    draft, proposal.currency, proposal.proposed_budget
                ):
                    violations.append("Quote one consistent amount and currency")
                if proposal.max_exclusivity_days not in (
                    None, context.campaign_terms.exclusivity_days
                ):
                    violations.append("Exclusivity must remain unchanged")
            if re.search(
                r"\b(?:agreed|accepted|confirmed|finalized|approved|booked)\b",
                draft,
                re.I,
            ):
                violations.append("Do not claim agreement in an offer or clarification")
    if _UNFOUNDED_ACCEPTANCE_RE.search(draft):
        violations.append(
            "draft claims confirmation or acceptance not supported by conversation history"
        )

    if recovery and proposal.action not in {
        "follow_up",
        "escalate",
        "decline",
        "clarify",
        "rematch",
    }:
        violations.append(f"unexpected recovery action '{proposal.action}'")

    return violations


def check_proposal_guardrails(
    proposal: Proposal,
    context: NegotiationContext,
    tool_results: dict[str, Any] | None = None,
    *,
    recovery: bool = False,
    allowed_actions: tuple[str, ...] | None = None,
    requires_human_intervention: bool = False,
) -> None:
    """Raise AIGuardrailViolation if any deterministic guardrail fails."""
    violations = evaluate_proposal_guardrails(
        proposal,
        context,
        tool_results,
        recovery=recovery,
        allowed_actions=allowed_actions,
        requires_human_intervention=requires_human_intervention,
    )
    if violations:
        raise AIGuardrailViolation("; ".join(violations))
