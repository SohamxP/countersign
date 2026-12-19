"""DealPilot OpenRouter-backed AI intelligence layer."""

from app.ai.adapter import DealPilotAIAdapter, create_adapter
from app.ai.errors import (
    AIConfigError,
    AIError,
    AIGuardrailViolation,
    AIOutputInvalid,
    AIProviderError,
    AIQuotaExhausted,
)

__all__ = [
    "AIConfigError",
    "AIError",
    "AIGuardrailViolation",
    "AIOutputInvalid",
    "AIProviderError",
    "AIQuotaExhausted",
    "DealPilotAIAdapter",
    "create_adapter",
]
