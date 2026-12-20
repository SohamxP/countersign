"""Take a snapshot, release the connection, and obtain a proposal for later validation."""

from app.models import deals, messages, pending_actions
from app.orchestration.demo import candidates, review_context
from app.orchestration.store import fetch, scoped
from app.schemas.contracts import ConversationMessage, IncomingEmail, Proposal
from app.tools.readonly import ToolSnapshot


class ScriptedProposals:
    async def recover_deal(self, context, tools):
        party = tools("get_waiting_party", {})["recipient"]
        return Proposal(
            action="follow_up",
            recipient=party,
            requires_approval=True,
            reason="Waiting for a response in this simulated conversation.",
            draft_message="Do you have any questions about the campaign terms?",
        )

    async def negotiate(self, context, tools):
        party = context.conversation_history[-1].sender_role
        return Proposal(
            action="clarify",
            recipient=party,
            requires_approval=True,
            reason="The latest reply needs clarification.",
            draft_message="Could you clarify which campaign terms you would like to change?",
        )


async def _snapshot(db, row):
    profiles = await candidates(db, row.workspace_id)
    query = (
        scoped(messages, row.workspace_id)
        .where(messages.c.deal_id == row.id)
        .order_by(messages.c.created_at, messages.c.id)
    )
    history = tuple(
        ConversationMessage(
            event_id=m.event_id,
            sender_role=m.sender_role,
            content=m.content,
            timestamp=m.occurred_at,
        )
        for m in (await db.execute(query)).mappings()
    )
    actions = (
        await db.execute(
            scoped(pending_actions, row.workspace_id)
            .where(pending_actions.c.deal_id == row.id)
            .order_by(pending_actions.c.deal_version.desc())
        )
    ).mappings()
    decisions = []
    found_offer = False
    for action in actions:
        approved = action.status == "approved" and action.action in {
            "pitch",
            "counteroffer",
        }
        if len(decisions) < 5 or (approved and not found_offer):
            decisions.append(
                {
                    "version": action.deal_version,
                    "status": action.status,
                    "action": action.action,
                    **{
                        key: action.proposal.get(key)
                        for key in ("recipient", "proposed_budget", "currency")
                    },
                }
            )
        found_offer |= approved
        if found_offer and len(decisions) >= 5:
            break
    return ToolSnapshot(
        decisions=tuple(decisions),
        context=review_context(row, profiles),
        history=history,
        alternatives=tuple(c for c in profiles if c.creator_id != row.creator_id),
    )


async def snapshot(sessions, job):
    async with sessions.begin() as db:
        row = await fetch(
            db, scoped(deals, job.workspace_id).where(deals.c.id == job.deal_id)
        )
        if row is None or row.state_version != job.payload["version"]:
            return None
        return await _snapshot(db, row)

async def dispatch(sessions, job, gateway):
    data = await snapshot(sessions, job)
    if not data:
        return None
    recovering = job.payload["kind"] == "recover"
    proposal, tools = await gateway.propose(job.deal_id, data, recovery=recovering)
    expected = (
        data.context.state.removeprefix("AWAITING_").lower()
        if recovering
        else data.history[-1].sender_role
    )
    if (
        proposal.action != ("follow_up" if recovering else "clarify")
        or proposal.recipient != expected
    ):
        raise ValueError("Unexpected proposal for demo step")
    return proposal, tools


async def dispatch_message(sessions, job, gateway):
    """Load a versioned input in a short transaction, then call the agent.

    This function returns a typed result only. The worker must recheck its
    lease and deal version before any write. It does not stage an action.
    """
    async with sessions.begin() as db:
        row = await fetch(
            db, scoped(deals, job.workspace_id).where(deals.c.id == job.deal_id)
        )
        if row is None or row.state_version != job.payload["version"]:
            return None
        message = await fetch(
            db,
            scoped(messages, row.workspace_id).where(
                messages.c.deal_id == row.id,
                messages.c.id == job.payload["message_id"],
            ),
        )
        if message is None or message.direction != "incoming":
            raise ValueError("Incoming message unavailable")
        if row.state == "RECEIVED" and message.sender_role == "brand":
            event = IncomingEmail(
                event_id=message.event_id,
                sender=message.sender,
                subject=message.subject,
                body=message.content,
                received_at=message.occurred_at,
            )
            context = None
        elif row.state == "NEGOTIATING" and message.sender_role in {"brand", "creator"}:
            event = ConversationMessage(
                event_id=message.event_id,
                sender_role=message.sender_role,
                content=message.content,
                timestamp=message.occurred_at,
            )
            data = await _snapshot(db, row)
            context = gateway.context_from_snapshot(row.id, data)
        else:
            raise ValueError("Unexpected incoming message or deal state")

    # No database session or lock is held during provider/network calls.
    if isinstance(event, IncomingEmail):
        return await gateway.analyze_email(event)
    return await gateway.interpret_response(event, context)
