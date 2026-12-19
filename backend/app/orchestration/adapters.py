"""Provider-independent boundary. Only the backend supplies context and tools."""

import asyncio
from threading import Lock
from app.orchestration.turn import Turn
from app.orchestration.diagnostics import current
from collections.abc import Callable
from typing import Protocol

from app.schemas.contracts import (
    ConversationMessage,
    EmailAnalysis,
    IncomingEmail,
    Interpretation,
    NegotiationContext,
    Proposal,
)
from app.tools.readonly import ToolSnapshot, invoke

ToolCall = Callable[[str, dict], dict]


class ProposalAdapter(Protocol):
    async def negotiate(
        self, context: NegotiationContext, tools: ToolCall
    ) -> Proposal: ...
    async def recover_deal(
        self, context: NegotiationContext, tools: ToolCall
    ) -> Proposal: ...


class AgentAdapter(ProposalAdapter, Protocol):
    async def analyze_email(self, email: IncomingEmail) -> EmailAnalysis: ...
    async def interpret_response(
        self, message: ConversationMessage, context: NegotiationContext
    ) -> Interpretation: ...


class Gateway:
    """Bound in-flight calls per process. Each proposal gets its own tool budget."""

    def __init__(
        self, adapter: ProposalAdapter, concurrency: int = 2, timeout: float = 25
    ):
        if concurrency < 1 or timeout <= 0:
            raise ValueError("Positive limits required")
        self.adapter = adapter
        self.slots = asyncio.Semaphore(concurrency)
        self.timeout = timeout

    async def _call(self, method, result_type, *args):
        async with asyncio.timeout(self.timeout), self.slots:
            result = await method(*args)
            if isinstance(result, result_type):
                result = result.model_dump(mode="python")
            return result_type.model_validate(result)

    async def analyze_email(self, email: IncomingEmail) -> EmailAnalysis:
        if not hasattr(self.adapter, "analyze_email"):
            raise RuntimeError("Email adapter unavailable")
        analysis = await self._call(self.adapter.analyze_email, EmailAnalysis, email)
        for item in analysis.evidence:
            if item.source_event_id != email.event_id or not any(
                item.excerpt in value
                for value in (email.body, email.subject, email.sender)
            ):
                raise ValueError("Evidence must quote the source email")
        return analysis

    async def interpret_response(
        self, message: ConversationMessage, context: NegotiationContext
    ) -> Interpretation:
        if not hasattr(self.adapter, "interpret_response"):
            raise RuntimeError("Interpretation adapter unavailable")
        return await self._call(
            self.adapter.interpret_response, Interpretation, message, context
        )

    @staticmethod
    def context_from_snapshot(deal_id: str, snapshot: ToolSnapshot) -> NegotiationContext:
        facts = snapshot.context
        creator = facts.creator
        return Turn(
            stage=facts.state, decisions=snapshot.decisions,
            deal_id=deal_id,
            state_version=facts.state_version,
            campaign_terms=facts.deal.terms,
            creator_profile=(
                {
                    "creator_id": creator.creator_id,
                    "niche": creator.niche,
                    "platforms": creator.platforms,
                }
                if creator
                else {}
            ),
            financial_constraints={
                "minimum_net": creator.minimum_net if creator else None,
                "currency": creator.currency if creator else None,
                "gross_limit": facts.deal.gross_limit,
            },
            conversation_history=snapshot.history,
            agency_policy={"commission_rate": facts.deal.commission_rate},
        )

    async def propose(
        self,
        deal_id: str,
        snapshot: ToolSnapshot,
        *,
        recovery=False,
        interpretation=None,
    ):
        context = self.context_from_snapshot(deal_id, snapshot)
        context = context.model_copy(update={"interpretation": interpretation})
        lock = Lock()
        calls = []
        attempts = 0

        def tools(name, arguments):
            nonlocal attempts
            with lock:
                attempts += 1
                if attempts > 6:
                    raise ValueError("Tool call limit reached")
            result = invoke(snapshot, name, arguments)
            with lock:
                calls.append(name)
                if trace := current.get():
                    trace.tools.append(name)
            return result

        method = self.adapter.recover_deal if recovery else self.adapter.negotiate
        result = await self._call(method, Proposal, context, tools)
        return result, tuple(calls)
