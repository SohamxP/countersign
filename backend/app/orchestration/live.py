"""Opt-in synthetic agent workflow: reasoning outside transactions, writes after validation.

The demo workspace provides one trusted seeded brand (fitness/Instagram).
This does not resolve real brand identities or authorize external communication.
"""

from dataclasses import dataclass

from app.orchestration.diagnostics import note
from app.engines.matching import rank_creators
from app.models import brands, deals, messages
from app.orchestration.acceptance import apply_explicit_acceptance
from app.orchestration.demo import campaign, candidates, stage
from app.orchestration.dispatch import dispatch_message, snapshot
from app.orchestration.store import fetch, scoped, transition
from app.schemas.contracts import CampaignTerms, EmailAnalysis, Interpretation, Proposal

DEMO_BRAND = "fitness"


@dataclass(frozen=True)
class PreparedMessage:
    result: EmailAnalysis | Interpretation
    proposal: Proposal | None = None
    creator_id: str | None = None
    tools: tuple[str, ...] = ()


def grounded_terms(analysis: EmailAnalysis) -> CampaignTerms:
    # Exact source excerpts are verified by Gateway.analyze_email.
    # Keep fields without cited evidence unknown, even if the model filled them.
    fields = {
        item.field.removeprefix("campaign_terms.") for item in analysis.evidence
    }
    return analysis.campaign_terms.model_copy(
        update={
            field: None
            for field in CampaignTerms.model_fields
            if field not in fields
        }
    )


def missing_terms(terms: CampaignTerms) -> tuple[str, ...]:
    return tuple(
        field
        for field in CampaignTerms.model_fields
        if getattr(terms, field) is None
        or (field == "deliverables" and not terms.deliverables)
    )


def choose_creator(deal, profiles):
    if missing_terms(deal.terms):
        return None
    eligible = next(
        (
            match
            for match in rank_creators(deal, profiles)
            if not match.clarification and match.financial.status == "feasible"
        ),
        None,
    )
    return (
        next(profile for profile in profiles if profile.creator_id == eligible.creator_id)
        if eligible
        else None
    )


def clarification(terms):
    fields = ", ".join(missing_terms(terms))
    return Proposal(
        action="clarify",
        recipient="brand",
        requires_approval=True,
        reason="Required campaign terms need confirmation.",
        draft_message=f"Could you confirm the following campaign terms: {fields}?",
    )


def supported_proposal(proposal, terms, *, initial=False):
    # Changing usage/deliverables/exclusivity and final acceptance need
    # explicit agreement evidence; do not silently update contractual terms.
    if (
        proposal.max_exclusivity_days is not None
        and proposal.max_exclusivity_days != terms.exclusivity_days
    ):
        return None
    if initial:
        if (proposal.action, proposal.recipient) not in {
            ("pitch", "creator"),
            ("clarify", "brand"),
        }:
            return None
    elif proposal.action not in {"counteroffer", "clarify"}:
        return None
    return proposal


async def prepare(sessions, job, gateway):
    result = await dispatch_message(sessions, job, gateway)
    if result is None:
        return None

    if isinstance(result, EmailAnalysis):
        if result.classification != "sponsorship":
            return PreparedMessage(result)
        terms = grounded_terms(result)
        if missing_terms(terms):
            return PreparedMessage(result, clarification(terms))
        data = await snapshot(sessions, job)
        if data is None:
            return None
        profiles = data.alternatives
        deal = data.context.deal.model_copy(
            update={"terms": terms, "brand_id": DEMO_BRAND}
        )
        selected = choose_creator(deal, profiles)
        if selected is None:
            return PreparedMessage(result)
        # Prepare temporary trusted context; don't update the database yet.
        context = data.context.model_copy(
            update={"deal": deal, "creator": selected, "state": "CREATOR_MATCHED"}
        )
        data = data.model_copy(
            update={
                "context": context,
                "alternatives": tuple(
                    p for p in profiles if p.creator_id != selected.creator_id
                ),
            }
        )
        proposal, tools = await gateway.propose(job.deal_id, data)
        return PreparedMessage(
            result,
            supported_proposal(proposal, terms, initial=True),
            selected.creator_id,
            tools,
        )

    note("intent="+result.intent)
    # A model's interpretation alone is not authorization to accept an offer.
    # Explicit refusals must not trigger a new solicitation.
    if result.intent in {"accept", "decline"}:
        return PreparedMessage(result)
    data = await snapshot(sessions, job)
    if data is None:
        return None
    proposal, tools = await gateway.propose(job.deal_id, data, interpretation=result)
    proposal = supported_proposal(proposal, data.context.deal.terms)
    if result.intent in {"unknown", "clarify", "conditional_accept"}:
        if proposal and proposal.action != "clarify":
            proposal = None
    return PreparedMessage(result, proposal, tools=tools)


async def apply(session, job, row, prepared: PreparedMessage):
    """Caller holds job/deal locks and has checked lease and state_version."""
    source = await fetch(
        session,
        scoped(messages, row.workspace_id).where(
            messages.c.deal_id == row.id,
            messages.c.id == job.payload["message_id"],
        ),
    )
    if source is None or source.direction != "incoming":
        raise ValueError("Incoming message unavailable at writeback")
    result = prepared.result

    if isinstance(result, EmailAnalysis):
        if row.state != "RECEIVED":
            raise ValueError("Unexpected state for email analysis")
        provenance = {
            "adapter": "injected",
            "source_event_id": source.event_id,
            "classification": result.classification,
            "evidence": [e.model_dump(mode="json") for e in result.evidence],
        }
        if result.classification != "sponsorship":
            # Surface for review without creating a pitch or offer.
            await transition(
                session, row, "CLARIFICATION_REQUIRED", provenance=provenance
            )
            return
        terms = grounded_terms(result)
        brand = await fetch(
            session, scoped(brands, row.workspace_id).where(brands.c.id == DEMO_BRAND)
        )
        if brand is None:
            raise ValueError("Seeded demo brand unavailable")
        profiles = await candidates(session, row.workspace_id)
        deal = campaign(row).model_copy(
            update={"terms": terms, "brand_id": brand.id}
        )
        selected = choose_creator(deal, profiles)
        if (selected.creator_id if selected else None) != prepared.creator_id:
            raise ValueError("Creator eligibility changed before writeback")
        provenance["brand_source"] = "seeded_demo_workspace"
        provenance["missing_fields"] = list(missing_terms(terms))
        row = await transition(
            session, row, "QUALIFIED",
            brand_id=brand.id, budget=terms.budget, currency=terms.currency,
            campaign_terms=terms.model_dump(mode="json"), provenance=provenance,
        )
        if selected:
            row = await transition(
                session, row, "CREATOR_MATCHED", creator_id=selected.creator_id
            )
        await stage(session, row, prepared.proposal)
        return

    if row.state != "NEGOTIATING":
        raise ValueError("Unexpected state for response interpretation")
    # Never alter the authorized campaign terms based on an interpretation.
    # Persist intent for review; existing policy guardrails validate proposals.
    row = await fetch(
        session,
        deals.update()
        .where(deals.c.id == row.id, deals.c.workspace_id == row.workspace_id)
        .values(
            provenance={
                **(row.provenance or {}),
                "last_interpretation": {
                    "event_id": source.event_id, "intent": result.intent
                },
            }
        )
        .returning(deals),
    )
    if await apply_explicit_acceptance(session, row, source, result):
        note("verified_acceptance")
        return
    if prepared.proposal is None:
        note("clarification_required")
    await stage(session, row, prepared.proposal)
