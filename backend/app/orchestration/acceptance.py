"""Explicit, amount-matched acceptance for synthetic live negotiations.

An inference result is only a signal to inspect the source message. The
restricted acceptance sentence is intentionally not a general contract parser.
"""

import re
from decimal import Decimal

from app.models import deals, messages, offers, pending_actions
from app.orchestration.demo import campaign, current_offer, review, stage
from app.orchestration.store import fetch, scoped, transition
from app.schemas.contracts import CampaignTerms, Proposal
from app.schemas.workflow import Confirmation

_EXPLICIT = re.compile(
    r"(?:I|We) (?:accept|approve) ([A-Z]{3}) "
    r"([0-9]{1,12}(?:\.[0-9]{1,2})?) gross "
    r"with all other campaign terms unchanged\.?",
    re.ASCII | re.IGNORECASE,
)


def explicit_acceptance(text, amount, currency):
    match = _EXPLICIT.fullmatch(" ".join(text.split()))
    return bool(
        match
        and match[1].upper() == currency
        and Decimal(match[2]) == amount
    )


def offer_matches(row, offer, *, changing_budget=False):
    terms = CampaignTerms.model_validate(offer.terms)
    current = campaign(row).terms
    return (
        terms.budget == offer.amount
        and terms.currency == offer.currency == row.currency
        and terms == current.model_copy(update={"budget": offer.amount})
        and (changing_budget or row.budget == offer.amount == current.budget)
    )


async def approved_proposal(session, row, offer, recipient):
    action = await fetch(
        session,
        scoped(pending_actions, row.workspace_id).where(
            pending_actions.c.deal_id == row.id,
            pending_actions.c.deal_version == offer.version,
            pending_actions.c.status == "approved",
        ),
    )
    if action is None or action.reviewed_at is None:
        return None
    proposal = Proposal.model_validate(action.proposal)
    if (
        action.action != proposal.action
        or proposal.action not in {"pitch", "counteroffer"}
        or proposal.recipient != recipient
        or proposal.proposed_budget != offer.amount
        or proposal.currency != offer.currency
        or (
            proposal.max_exclusivity_days is not None
            and proposal.max_exclusivity_days
            != CampaignTerms.model_validate(offer.terms).exclusivity_days
        )
    ):
        return None
    return action, proposal


async def incoming(session, row, event_id, role):
    return await fetch(
        session,
        scoped(messages, row.workspace_id).where(
            messages.c.deal_id == row.id,
            messages.c.event_id == event_id,
            messages.c.direction == "incoming",
            messages.c.sender_role == role,
            messages.c.simulated,
        ),
    )


async def live_agreement_proposal(session, row, proof, offer):
    """Re-read the two original acceptance messages and approved offers."""
    provenance = row.provenance or {}
    prior_version = provenance.get("live_brand_offer_version")
    if (
        provenance.get("adapter") != "injected"
        or not isinstance(prior_version, int)
        or prior_version >= offer.version
        or proof.offer_version != offer.version
        or proof.creator_id != row.creator_id
        or proof.brand_event_id != provenance.get("budget_event_id")
        or proof.brand_event_id == proof.creator_event_id
        or not offer_matches(row, offer)
    ):
        return None
    prior = await fetch(
        session,
        scoped(offers, row.workspace_id).where(
            offers.c.deal_id == row.id,
            offers.c.version == prior_version,
            offers.c.status == "superseded",
        ),
    )
    if (
        prior is None
        or not offer_matches(row, prior)
        or CampaignTerms.model_validate(prior.terms)
        != CampaignTerms.model_validate(offer.terms)
    ):
        return None
    brand = await incoming(session, row, proof.brand_event_id, "brand")
    creator = await incoming(session, row, proof.creator_event_id, "creator")
    brand_approval = await approved_proposal(session, row, prior, "brand")
    creator_approval = await approved_proposal(session, row, offer, "creator")
    if (
        brand is None
        or creator is None
        or brand_approval is None
        or creator_approval is None
        or not explicit_acceptance(brand.content, offer.amount, offer.currency)
        or not explicit_acceptance(creator.content, offer.amount, offer.currency)
        or not (
            brand_approval[0].reviewed_at <= brand.created_at
            <= creator_approval[0].reviewed_at <= creator.created_at
        )
    ):
        return None
    return creator_approval[1]


async def apply_explicit_acceptance(session, row, source, interpretation):
    """Return True only when the live acceptance was safely staged."""
    if (
        (row.provenance or {}).get("adapter") != "injected"
        or not source.simulated
        or source.sender_role not in {"brand", "creator"}
        or interpretation.intent != "accept"
    ):
        return False
    brand_reply = source.sender_role == "brand"
    offer = await current_offer(session, row, source.sender_role)
    if (
        offer is None
        or not offer_matches(row, offer, changing_budget=brand_reply)
        or not explicit_acceptance(source.content, offer.amount, offer.currency)
    ):
        return False
    # If the model supplied terms, they may not contradict the offer.
    accepted_terms = CampaignTerms.model_validate(offer.terms)
    if any(
        getattr(interpretation.terms, field) is not None
        and getattr(interpretation.terms, field) != getattr(accepted_terms, field)
        for field in CampaignTerms.model_fields
    ):
        return False
    approval = await approved_proposal(session, row, offer, source.sender_role)
    if (
        approval is None
        or approval[0].reviewed_at > source.created_at
        or not (await review(session, row, approval[1], row.state_version)).ready_for_review
    ):
        return False

    if brand_reply:
        # This is an explicit simulated inbound authorization, not an AI
        # estimate. Sending the resulting counteroffer still needs approval.
        row = await fetch(
            session,
            deals.update()
            .where(deals.c.workspace_id == row.workspace_id, deals.c.id == row.id)
            .values(
                budget=offer.amount,
                campaign_terms=offer.terms,
                provenance={
                    **row.provenance,
                    "budget_event_id": source.event_id,
                    "live_brand_offer_version": offer.version,
                },
            )
            .returning(deals),
        )
        await stage(
            session,
            row,
            Proposal(
                action="counteroffer",
                recipient="creator",
                proposed_budget=offer.amount,
                currency=offer.currency,
                requires_approval=True,
                reason="Brand explicitly accepted the approved counteroffer.",
                draft_message=(
                    f"The brand approved {offer.currency} {offer.amount:.2f} gross "
                    "with all other campaign terms unchanged. Do you accept?"
                ),
            ),
        )
        return True

    # A live initial pitch without a separately verified brand acceptance
    # remains a clarification case. No model-only agreement is allowed.
    if not row.provenance.get("live_brand_offer_version"):
        return False
    proof = Confirmation(
        offer_version=offer.version,
        creator_id=row.creator_id,
        brand_event_id=row.provenance["budget_event_id"],
        creator_event_id=source.event_id,
    )
    if not await live_agreement_proposal(session, row, proof, offer):
        return False
    row = await transition(session, row, "PENDING_APPROVAL")
    await session.execute(
        pending_actions.insert().values(
            workspace_id=row.workspace_id,
            deal_id=row.id,
            deal_version=row.state_version,
            action="confirm",
            draft="",
            proposal=proof.model_dump(mode="json"),
        )
    )
    return True
