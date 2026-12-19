"""Backend-owned tool dispatch over a pre-authorized snapshot. No I/O."""

from typing import Literal

from app.engines.finance import calculate_creator_net, calculate_required_brand_budget
from app.engines.matching import (
    Candidate,
    assess_finances,
    check_availability,
    check_exclusivity,
    find_alternative_creators,
)
from app.engines.policy import ReviewContext, validate_counteroffer
from app.schemas.contracts import Contract, ConversationMessage, Money, Proposal


class Lookup(Contract):
    name: Literal[
        "get_deal_terms",
        "get_waiting_party",
        "get_creator_profile",
        "get_negotiation_history",
        "check_availability",
        "check_exclusivity",
        "calculate_feasible_offer",
        "calculate_required_brand_budget",
        "find_alternative_creators",
    ]


class Net(Contract):
    name: Literal["calculate_creator_net"]
    gross: Money


class Counteroffer(Contract):
    name: Literal["validate_counteroffer"]
    proposal: Proposal


class ToolSnapshot(Contract):
    """Construct from authorized backend data only, never from model arguments."""

    context: ReviewContext
    history: tuple[ConversationMessage, ...]
    decisions: tuple[dict, ...] = ()
    alternatives: tuple[Candidate, ...] = ()


def invoke(snapshot: ToolSnapshot, name: str, arguments: dict) -> dict:
    """Only name and arguments are supplied by the model."""
    if not isinstance(arguments, dict) or "name" in arguments:
        raise ValueError("Expected a tool argument object without a name override")
    context = snapshot.context
    deal, creator = context.deal, context.creator
    if name == "validate_counteroffer":
        request = Counteroffer(name=name, **arguments)
        result = validate_counteroffer(
            request.proposal, context, expected_version=context.state_version
        )
        return {
            "blockers": list(result.blockers),
            "ready_for_review": result.ready_for_review,
        }
    if name == "calculate_creator_net":
        net = Net(name=name, **arguments)
        if deal.commission_rate is None or deal.terms.currency is None:
            return {"status": "unknown"}
        amount = calculate_creator_net(
            net.gross, deal.commission_rate, currency=deal.terms.currency
        )
        return {"creator_net": str(amount), "currency": deal.terms.currency}

    Lookup(name=name, **arguments)
    if name == "get_waiting_party":
        return {
            "recipient": {"AWAITING_BRAND": "brand", "AWAITING_CREATOR": "creator"}.get(
                context.state
            )
        }
    if name == "get_deal_terms":
        return deal.terms.model_dump(mode="json")
    if name == "get_negotiation_history":
        return {
            "messages": [
                message.model_dump(mode="json") for message in snapshot.history
            ]
        }
    if creator is None:
        return {"status": "missing_creator"}
    if name == "get_creator_profile":
        return creator.model_dump(mode="json", exclude={"blocked_brands"})
    if name == "check_availability":
        return {"status": check_availability(deal, creator)}
    if name == "check_exclusivity":
        return {"status": check_exclusivity(deal, creator)}
    if name == "calculate_feasible_offer":
        return assess_finances(deal, creator).model_dump(mode="json")
    if name == "calculate_required_brand_budget":
        if (
            deal.commission_rate is None
            or creator.minimum_net is None
            or not creator.currency
            or creator.currency != deal.terms.currency
        ):
            return {"status": "unknown"}
        amount = calculate_required_brand_budget(
            creator.minimum_net, deal.commission_rate, currency=creator.currency
        )
        return {"required_gross": str(amount), "currency": creator.currency}
    if name == "find_alternative_creators":
        matches = find_alternative_creators(
            deal, snapshot.alternatives, creator.creator_id
        )
        return {"matches": [match.model_dump(mode="json") for match in matches]}
    raise ValueError("Unsupported tool")
