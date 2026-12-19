"""Negotiation reply interpretation agent."""

from __future__ import annotations

from app.ai.errors import AIOutputInvalid, AIProviderError, AIQuotaExhausted
from app.ai.prompts.interpretation import build_interpretation_messages
from app.ai.providers.base import BaseLLMProvider
from app.ai.validation import validate_or_repair
from app.schemas.contracts import (
    ConversationMessage,
    Interpretation,
    NegotiationContext,
)


RESPONSE_PROMPT_VERSION = "3"


async def interpret_response(
    message: ConversationMessage,
    context: NegotiationContext,
    provider: BaseLLMProvider,
) -> Interpretation:
    """Interpret a brand or creator reply relative to the current negotiation context."""
    messages = build_interpretation_messages(message, context)
    try:
        result = await provider.generate_structured(
            messages,
            Interpretation,
            max_tokens=512,
            prompt_version=RESPONSE_PROMPT_VERSION,
        )
        return await validate_or_repair(result, Interpretation, provider, messages)
    except Exception as exc:
        if isinstance(exc, (AIQuotaExhausted, AIProviderError, AIOutputInvalid)):
            raise
        return await validate_or_repair(str(exc), Interpretation, provider, messages)
