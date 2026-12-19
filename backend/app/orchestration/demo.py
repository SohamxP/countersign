"""Scripted fixture adapter. No inference, parsing of arbitrary text, or external I/O."""

import json
from pathlib import Path

from app.engines.matching import Candidate, Deal, rank_creators
from app.engines.policy import ReviewContext, validate_proposed_action
from app.models import creators, deals, messages, offers, pending_actions
from app.orchestration.store import fetch, scoped, transition
from app.schemas.contracts import CampaignTerms, Proposal
from app.schemas.workflow import Confirmation

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


def body(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())["body"]


COMPLETE = body("CompleteEmail")
INCOMPLETE = body("IncomingEmail")
OBJECTION = body("CreatorReply")
BRAND_YES = body("BrandAcceptance")
CREATOR_ACCEPTANCES = {body("CreatorAcceptance"): 6500, body("InitialAcceptance"): 6000}


def campaign(row):
    return Deal(
        terms=CampaignTerms.model_validate(row.campaign_terms or {}),
        commission_rate="0.20",
        platform="Instagram",
        niche="fitness",
        brand_id=row.brand_id,
    )


async def candidates(session, workspace):
    rows = (
        await session.execute(
            scoped(creators, workspace)
            .order_by(creators.c.id)
            .with_for_update(read=True)
        )
    ).mappings()
    return [
        Candidate(
            creator_id=c.id,
            niche=c.niche,
            platforms=c.platforms,
            currency=c.currency,
            minimum_net=c.minimum_net,
            engagement=c.engagement,
            available=(c.availability or {}).get("available"),
            available_from=(c.availability or {}).get("available_from"),
            blocked_brands=(c.exclusivity or {}).get("blocked_brands"),
            max_exclusivity_days=(c.exclusivity or {}).get("max_exclusivity_days"),
        )
        for c in rows
    ]


async def review(session, row, proposal, version):
    profiles = await candidates(session, row.workspace_id)
    selected = next((c for c in profiles if c.creator_id == row.creator_id), None)
    context = ReviewContext(
        deal=campaign(row),
        creator=selected,
        state=row.state,
        state_version=row.state_version,
        permitted_recipients=("brand", "creator"),
    )
    return validate_proposed_action(proposal, context, expected_version=version)


async def current_offer(session, row, recipient):
    # Follow-ups do not replace the last approved financial proposal.
    offer = await fetch(
        session,
        scoped(offers, row.workspace_id).where(
            offers.c.deal_id == row.id, offers.c.status == "proposed"
        ),
    )
    if not offer:
        return None
    action = await fetch(
        session,
        scoped(pending_actions, row.workspace_id).where(
            pending_actions.c.deal_id == row.id,
            pending_actions.c.deal_version == offer.version,
            pending_actions.c.status == "approved",
        ),
    )
    if not action or action.proposal["recipient"] != recipient:
        return None
    return offer


async def agreement_proposal(session, row, proof, offer):
    """Re-read the exact parties' messages and approved proposal at decision time."""
    evidence = (
        await session.execute(
            scoped(messages, row.workspace_id).where(
                messages.c.deal_id == row.id,
                messages.c.direction == "incoming",
                messages.c.event_id.in_([proof.brand_event_id, proof.creator_event_id]),
            )
        )
    ).mappings()
    by_event = {m.event_id: (m.sender_role, m.content) for m in evidence}
    brand_body = BRAND_YES if offer.amount == 6500 else COMPLETE
    if by_event.get(proof.brand_event_id) != ("brand", brand_body):
        return None
    sender, content = by_event.get(proof.creator_event_id, (None, None))
    if sender != "creator" or CREATOR_ACCEPTANCES.get(content) != offer.amount:
        return None
    action = await fetch(
        session,
        scoped(pending_actions, row.workspace_id).where(
            pending_actions.c.deal_id == row.id,
            pending_actions.c.deal_version == offer.version,
            pending_actions.c.status == "approved",
        ),
    )
    proposal = Proposal.model_validate(action.proposal)
    if proposal.proposed_budget == offer.amount and proposal.currency == offer.currency:
        return proposal
    return None


async def process(session, job, row):
    if job.payload.get("kind") == "recover":
        if (
            not row.stalled_at
            or not row.recovery
            or row.recovery["resume"] != row.state
        ):
            return
        await stage(
            session,
            row,
            Proposal(
                action="follow_up",
                recipient="brand" if row.state == "AWAITING_BRAND" else "creator",
                reason="Waiting for a response in this simulated conversation.",
                draft_message="Do you have any questions about the campaign terms?",
                requires_approval=True,
            ),
        )
        return
    message = await fetch(
        session,
        scoped(messages, row.workspace_id).where(
            messages.c.deal_id == row.id, messages.c.id == job.payload["message_id"]
        ),
    )
    proposal = None
    if row.state == "RECEIVED" and message.content in (COMPLETE, INCOMPLETE):
        if message.content == COMPLETE:
            terms = CampaignTerms(
                budget=6000,
                currency="USD",
                deliverables=["Two Instagram Reels"],
                deadline="2030-06-01T00:00:00Z",
                payment_terms="Net 30",
                usage_rights="Organic only",
                exclusivity_days=0,
            )
        else:
            terms = CampaignTerms(
                budget=5000, deliverables=["Two Reels", "Three Stories"]
            )
        row = await transition(
            session,
            row,
            "QUALIFIED",
            brand_id="fitness",
            budget=terms.budget,
            currency=terms.currency,
            campaign_terms=terms.model_dump(mode="json"),
            provenance={
                "source_event_id": message.event_id,
                "adapter": "scripted_demo",
            },
        )
        if message.content == INCOMPLETE:
            proposal = Proposal(
                action="clarify",
                recipient="brand",
                requires_approval=True,
                reason="Campaign terms are incomplete.",
                draft_message="Could you confirm currency, deadline, payment, usage rights and exclusivity?",
            )
        else:
            ranked = rank_creators(
                campaign(row), await candidates(session, row.workspace_id)
            )
            eligible = next(
                (
                    m
                    for m in ranked
                    if not m.clarification and m.financial.status == "feasible"
                ),
                None,
            )
            if eligible:
                row = await transition(
                    session, row, "CREATOR_MATCHED", creator_id=eligible.creator_id
                )
                proposal = Proposal(
                    action="pitch",
                    recipient="creator",
                    requires_approval=True,
                    proposed_budget=terms.budget,
                    currency=terms.currency,
                    reason="Matched the scripted fitness campaign within budget.",
                    draft_message="Interested in two Instagram Reels for USD 6000 gross (USD 4800 net)?",
                )
    elif (
        row.state == "NEGOTIATING"
        and message.sender_role == "creator"
        and message.content == OBJECTION
    ):
        proposal = Proposal(
            action="counteroffer",
            recipient="brand",
            requires_approval=True,
            proposed_budget=6500,
            currency="USD",
            reason="Creator requested a higher gross fee.",
            draft_message="Could you increase the gross budget to USD 6500?",
        )
    elif (
        row.state == "NEGOTIATING"
        and message.sender_role == "brand"
        and message.content == BRAND_YES
    ):
        offer = await current_offer(session, row, "brand")
        if offer and offer.amount == 6500 and offer.currency == "USD":
            row = await fetch(
                session,
                deals.update()
                .where(deals.c.workspace_id == row.workspace_id, deals.c.id == row.id)
                .values(
                    budget=offer.amount,
                    campaign_terms=offer.terms,
                    provenance={**row.provenance, "budget_event_id": message.event_id},
                )
                .returning(deals),
            )
            proposal = Proposal(
                action="counteroffer",
                recipient="creator",
                requires_approval=True,
                proposed_budget=offer.amount,
                currency=offer.currency,
                reason="Brand accepted the requested fee.",
                draft_message="The brand approved USD 6500 gross. Do you accept with the other terms unchanged?",
            )
    elif (
        row.state == "NEGOTIATING"
        and message.sender_role == "creator"
        and message.content in CREATOR_ACCEPTANCES
    ):
        offer = await current_offer(session, row, "creator")
        if (
            offer
            and offer.amount == CREATOR_ACCEPTANCES[message.content]
            and offer.amount == row.budget
            and offer.currency == "USD"
        ):
            confirmation = Confirmation(
                offer_version=offer.version,
                creator_id=row.creator_id,
                brand_event_id=row.provenance.get(
                    "budget_event_id", row.provenance["source_event_id"]
                ),
                creator_event_id=message.event_id,
            )
            row = await transition(session, row, "PENDING_APPROVAL")
            await session.execute(
                pending_actions.insert().values(
                    workspace_id=row.workspace_id,
                    deal_id=row.id,
                    deal_version=row.state_version,
                    action="confirm",
                    draft="",
                    proposal=confirmation.model_dump(mode="json"),
                )
            )
            return
    await stage(session, row, proposal)


async def stage(session, row, proposal):
    if (
        not proposal
        or not (
            await review(session, row, proposal, row.state_version)
        ).ready_for_review
    ):
        await transition(session, row, "CLARIFICATION_REQUIRED")
        return
    row = await transition(session, row, "PENDING_APPROVAL")
    await session.execute(
        pending_actions.insert().values(
            workspace_id=row.workspace_id,
            deal_id=row.id,
            action=proposal.action,
            proposal=proposal.model_dump(mode="json"),
            draft=proposal.draft_message,
            deal_version=row.state_version,
        )
    )
    if proposal.proposed_budget is not None:
        await session.execute(
            offers.update()
            .where(
                offers.c.workspace_id == row.workspace_id,
                offers.c.deal_id == row.id,
                offers.c.status == "proposed",
            )
            .values(status="superseded")
        )
        await session.execute(
            offers.insert().values(
                workspace_id=row.workspace_id,
                deal_id=row.id,
                version=row.state_version,
                status="proposed",
                amount=proposal.proposed_budget,
                currency=proposal.currency,
                terms={**row.campaign_terms, "budget": str(proposal.proposed_budget)},
            )
        )
