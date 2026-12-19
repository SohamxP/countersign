"""Typed exceptions for the DealPilot AI layer and secret redaction helpers."""

from __future__ import annotations

import re

_OPENROUTER_KEY_RE = re.compile(r"sk-or-[A-Za-z0-9\-_]{8,}")
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9\-_.~+/]+=*", re.IGNORECASE)


def redact_secret(text: str, secret: str | None = None) -> str:
    """Scrub API keys and bearer tokens from log or error text."""
    cleaned = text
    if secret:
        cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = _OPENROUTER_KEY_RE.sub("sk-or-[REDACTED]", cleaned)
    cleaned = _BEARER_RE.sub(r"\1[REDACTED]", cleaned)
    return cleaned


class AIError(Exception):
    """Base error for all AI layer failures."""


class AIConfigError(AIError, ValueError):
    """Invalid or unsafe AI configuration (e.g. missing key, non-free model)."""


class AIQuotaExhausted(AIError):
    """OpenRouter free-tier quota or local daily budget exhausted. Do not retry."""


class AIProviderError(AIError):
    """Upstream provider request failed after permitted retries/fallback."""


class AIOutputInvalid(AIError):
    """Model output failed JSON parsing or Pydantic validation after repair."""


class AIGuardrailViolation(AIError):
    """Generated proposal violated deterministic safety or policy guardrails."""
