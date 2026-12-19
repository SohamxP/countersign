"""Email classification and evidence-verified campaign term extraction agent."""

from __future__ import annotations

from typing import Any

from app.ai.prompts.email import build_email_messages, build_evidence_retry_messages
from app.ai.providers.base import BaseLLMProvider
from app.ai.validation import (
    partition_email_evidence,
    strip_unverified_evidence,
    validate_or_repair,
)
from app.schemas.contracts import EmailAnalysis, IncomingEmail


EMAIL_PROMPT_VERSION = "2"


async def _request_analysis(
    provider: BaseLLMProvider, messages: list[dict[str, Any]]
) -> EmailAnalysis:
    try:
        result = await provider.generate_structured(
            messages,
            EmailAnalysis,
            max_tokens=1024,
            prompt_version=EMAIL_PROMPT_VERSION,
        )
        return await validate_or_repair(result, EmailAnalysis, provider, messages)
    except Exception as exc:
        # If generate_structured failed on parsing/validation (not quota/provider),
        # validate_or_repair handles one repair turn via provider.generate.
        from app.ai.errors import AIOutputInvalid, AIProviderError, AIQuotaExhausted

        if isinstance(exc, (AIQuotaExhausted, AIProviderError, AIOutputInvalid)):
            raise
        raw = getattr(exc, "raw", None)
        return await validate_or_repair(
            raw if raw is not None else str(exc), EmailAnalysis, provider, messages
        )


async def analyze_email(
    email: IncomingEmail,
    provider: BaseLLMProvider,
) -> EmailAnalysis:
    """Classify an incoming brand email and verify every evidence excerpt verbatim."""
    messages = build_email_messages(email)
    analysis = await _request_analysis(provider, messages)

    _, invalid = partition_email_evidence(email, analysis)
    if invalid:
        invalid_payload = [
            {
                "field": item.field,
                "source_event_id": item.source_event_id,
                "excerpt": item.excerpt,
            }
            for item in invalid
        ]
        retry_messages = build_evidence_retry_messages(messages, invalid_payload)
        analysis = await _request_analysis(provider, retry_messages)

    # Final hard guarantee: never return unverified evidence excerpts.
    return strip_unverified_evidence(email, analysis)
