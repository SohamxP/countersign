"""Provider-independent boundary. Only the backend supplies context and tools."""

import asyncio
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


class AgentAdapter(Protocol):
    async def analyze_email(self, email: IncomingEmail) -> EmailAnalysis: ...
    async def interpret_response(
        self, message: ConversationMessage, context: NegotiationContext
    ) -> Interpretation: ...
    async def negotiate(
        self, context: NegotiationContext, tools: ToolCall
    ) -> Proposal: ...
    async def recover_deal(
        self, context: NegotiationContext, tools: ToolCall
    ) -> Proposal: ...


class Gateway:
    """Bound in-flight calls per process. Each proposal gets its own tool budget."""

    def __init__(
        self, adapter: AgentAdapter, concurrency: int = 2, timeout: float = 15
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

    async def analyze_email(self, email):
        return await self._call(self.adapter.analyze_email, EmailAnalysis, email)

    async def interpret_response(self, message, context):
        return await self._call(
            self.adapter.interpret_response, Interpretation, message, context
        )

    async def propose(self, deal_id: str, snapshot: ToolSnapshot, *, recovery=False):
        facts = snapshot.context
        creator = facts.creator
        context = NegotiationContext(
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
        calls = []

        def tools(name, arguments):
            if len(calls) >= 6:
                raise ValueError("Tool call limit reached")
            calls.append(name)
            return invoke(snapshot, name, arguments)

        method = self.adapter.recover_deal if recovery else self.adapter.negotiate
        result = await self._call(method, Proposal, context, tools)
        return result, tuple(calls)
