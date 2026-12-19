"""Preflight for manager review. No persistence, authorization to send, or transitions."""

from app.engines.matching import Candidate, Deal, assess_finances, constraints
from app.schemas.contracts import Contract, Proposal, Role, State
from pydantic import Field

REVIEWABLE = {
    "QUALIFIED",
    "CREATOR_MATCHED",
    "NEGOTIATING",
    "AWAITING_BRAND",
    "AWAITING_CREATOR",
    "CLARIFICATION_REQUIRED",
    "PENDING_APPROVAL",
}
RECIPIENTS = {
    "pitch": {"creator"},
    "counteroffer": {"brand", "creator"},
    "clarify": {"brand", "creator"},
    "decline": {"brand", "creator"},
    "follow_up": {"brand", "creator"},
    "escalate": {"manager"},
    "rematch": {"manager"},
}


class ReviewContext(Contract):
    """Trusted live facts, supplied by the backend only."""

    deal: Deal
    creator: Candidate | None
    state: State
    state_version: int = Field(ge=1, strict=True)
    permitted_recipients: tuple[Role, ...]


class Review(Contract):
    blockers: tuple[str, ...]

    @property
    def ready_for_review(self) -> bool:
        return not self.blockers


def _offer_checks(proposal: Proposal, context: ReviewContext) -> list[str]:
    deal, creator = context.deal, context.creator
    terms = deal.terms
    errors = []
    if creator is None:
        return ["missing_creator"]
    for field in (
        "budget",
        "currency",
        "deadline",
        "payment_terms",
        "usage_rights",
        "exclusivity_days",
    ):
        if getattr(terms, field) is None:
            errors.append(f"missing_{field}")
    if not terms.deliverables:
        errors.append("missing_deliverables")
    if proposal.proposed_budget is None:
        errors.append("missing_proposed_budget")
    if proposal.currency != terms.currency:
        errors.append("currency_mismatch")
    if errors:
        return errors

    amount = proposal.proposed_budget
    days = proposal.max_exclusivity_days
    if (
        days is not None
        and days != terms.exclusivity_days
        and (proposal.recipient != "brand" or days > terms.exclusivity_days)
    ):
        errors.append("unapproved_exclusivity_change")
    if proposal.recipient == "creator" and amount > terms.budget:
        errors.append("exceeds_brand_budget")
    proposed = terms.model_copy(
        update={
            "budget": amount,
            "exclusivity_days": days if days is not None else terms.exclusivity_days,
        }
    )
    updated = deal.model_copy(update={"terms": proposed})
    for key, check in constraints(updated, creator).items():
        if check != "pass":
            errors.append(f"{key}_{check}")
    result = assess_finances(updated, creator)
    if result.status != "feasible":
        errors.append(f"financial_{result.status}")
        errors.extend(result.missing)
    return errors


def validate_proposed_action(
    proposal: Proposal, context: ReviewContext, *, expected_version: int
) -> Review:
    """Compare a stored dispatch version with fresh context before each review."""
    errors = []
    if expected_version != context.state_version:
        errors.append("stale_version")
    if context.state not in REVIEWABLE:
        errors.append("state_not_reviewable")
    if (
        proposal.recipient not in RECIPIENTS[proposal.action]
        or proposal.recipient not in context.permitted_recipients
    ):
        errors.append("recipient_not_permitted")
    if proposal.recipient == "brand" and not context.deal.brand_id:
        errors.append("missing_brand")
    if proposal.recipient == "creator" and context.creator is None:
        errors.append("missing_creator")
    if proposal.action in {"pitch", "counteroffer"}:
        if context.state == "QUALIFIED":
            errors.append("creator_not_matched")
        errors.extend(_offer_checks(proposal, context))
    elif any(
        value is not None
        for value in (
            proposal.proposed_budget,
            proposal.currency,
            proposal.max_exclusivity_days,
        )
    ):
        errors.append("unexpected_offer_terms")
    return Review(blockers=tuple(dict.fromkeys(errors)))


def validate_counteroffer(
    proposal: Proposal, context: ReviewContext, *, expected_version: int
) -> Review:
    if proposal.action != "counteroffer":
        return Review(blockers=("expected_counteroffer",))
    return validate_proposed_action(
        proposal, context, expected_version=expected_version
    )
