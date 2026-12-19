"""Take a snapshot, release the connection, and obtain a proposal for later validation."""

from app.models import deals, messages
from app.orchestration.demo import candidates, review_context
from app.orchestration.store import fetch, scoped
from app.schemas.contracts import ConversationMessage, Proposal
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


async def snapshot(sessions, job):
    async with sessions.begin() as db:
        row = await fetch(
            db, scoped(deals, job.workspace_id).where(deals.c.id == job.deal_id)
        )
        if row.state_version != job.payload["version"]:
            return None
        profiles = await candidates(db, job.workspace_id)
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
        return ToolSnapshot(
            context=review_context(row, profiles),
            history=history,
            alternatives=tuple(c for c in profiles if c.creator_id != row.creator_id),
        )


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
