"""Provider-agnostic LLM interface, tool turn types, and output cleanup helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import BaseModel

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_UNCLOSED_THINK_RE = re.compile(r"<think>.*$", re.DOTALL | re.IGNORECASE)
_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


def strip_reasoning(text: str) -> str:
    """Remove <think>...</think> reasoning blocks emitted by reasoning models."""
    if not text:
        return ""
    cleaned = _THINK_BLOCK_RE.sub("", text)
    cleaned = _UNCLOSED_THINK_RE.sub("", cleaned)
    return cleaned.strip()


def extract_json_text(text: str) -> str:
    """Strip reasoning/code fences and extract the outermost JSON object or array."""
    cleaned = strip_reasoning(text)
    if not cleaned:
        return ""

    fence_match = _CODE_FENCE_RE.search(cleaned)
    if fence_match:
        candidate = fence_match.group(1).strip()
        if candidate.startswith(("{", "[")):
            cleaned = candidate

    start = cleaned.find("{")
    if start == -1:
        return cleaned

    depth = 0
    in_string = False
    escape = False
    for idx in range(start, len(cleaned)):
        ch = cleaned[idx]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return cleaned[start : idx + 1]

    return cleaned[start:]


@dataclass(frozen=True)
class LLMUsage:
    """Non-sensitive telemetry returned from a single LLM request."""

    model: str = ""
    latency_ms: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True)
class ToolCallRequest:
    """A single tool call requested by the model."""

    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    raw_arguments: str | None = None
    parse_error: str | None = None


@dataclass(frozen=True)
class ToolTurn:
    """Result of a tool-enabled LLM turn: either final text or requested tool calls."""

    content: str | None = None
    tool_calls: tuple[ToolCallRequest, ...] = ()
    model: str = ""
    usage: LLMUsage | None = None


class BaseLLMProvider(Protocol):
    """Minimal async interface that all DealPilot AI agents depend on."""

    async def generate(self, messages: list[dict[str, Any]], **kw: Any) -> str: ...

    async def generate_structured(
        self, messages: list[dict[str, Any]], schema: type[BaseModel], **kw: Any
    ) -> BaseModel: ...

    async def generate_with_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        **kw: Any,
    ) -> ToolTurn: ...
