"""Main DealPilot AI adapter implementing the backend's AgentAdapter protocol."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.ai.agents import (
    email_agent,
    negotiation_agent,
    recovery_agent,
    response_agent,
)
from app.ai.config import AIConfig, load_config
from app.ai.providers.base import BaseLLMProvider
from app.schemas.contracts import (
    ConversationMessage,
    EmailAnalysis,
    IncomingEmail,
    Interpretation,
    NegotiationContext,
    Proposal,
)

ToolCall = Callable[[str, dict[str, Any]], dict[str, Any]]


class DealPilotAIAdapter:
    """Async adapter plugged into backend/app/orchestration/adapters.py Gateway."""

    def __init__(self, provider: BaseLLMProvider, config: AIConfig) -> None:
        self.provider = provider
        self.config = config

    async def analyze_email(self, email: IncomingEmail) -> EmailAnalysis:
        return await email_agent.analyze_email(email, self.provider)

    async def interpret_response(
        self, message: ConversationMessage, context: NegotiationContext
    ) -> Interpretation:
        return await response_agent.interpret_response(message, context, self.provider)

    async def negotiate(
        self, context: NegotiationContext, tools: ToolCall
    ) -> Proposal:
        return await negotiation_agent.negotiate(
            context,
            tools,
            self.provider,
            mode=self.config.negotiation_mode,
            max_iterations=self.config.max_tool_iterations,
            max_tool_calls=self.config.max_tool_calls,
        )

    async def recover_deal(
        self, context: NegotiationContext, tools: ToolCall
    ) -> Proposal:
        return await recovery_agent.recover_deal(
            context,
            tools,
            self.provider,
            mode=self.config.recovery_mode,
            max_iterations=self.config.max_tool_iterations,
            max_tool_calls=self.config.max_tool_calls,
        )


def create_adapter() -> DealPilotAIAdapter:
    """Synchronous zero-arg factory loaded via AI_ADAPTER_FACTORY.

    Performs no network I/O and validates configuration immediately.
    """
    from app.ai.providers.openrouter import OpenRouterProvider

    cfg = load_config()
    provider = OpenRouterProvider(cfg)
    return DealPilotAIAdapter(provider, cfg)
