"""Scripted FakeProvider for deterministic, zero-network unit & mock eval tests."""

from __future__ import annotations

import copy
import json
from collections import deque
from collections.abc import Iterable
from typing import Any

from pydantic import BaseModel

from app.ai.providers.base import LLMUsage, ToolTurn, extract_json_text


class FakeProvider:
    """Drop-in BaseLLMProvider returning scripted responses and recording calls."""

    def __init__(
        self,
        *,
        generate_responses: Iterable[Any] = (),
        structured_responses: Iterable[Any] = (),
        tool_turns: Iterable[Any] = (),
        default_model: str = "nex-agi/nex-n2-pro:free",
    ) -> None:
        self.default_model = default_model
        self._generate = deque(generate_responses)
        self._structured = deque(structured_responses)
        self._tool_turns = deque(tool_turns)
        self.calls: list[dict[str, Any]] = []

    def queue_generate(self, *items: Any) -> None:
        self._generate.extend(items)

    def queue_structured(self, *items: Any) -> None:
        self._structured.extend(items)

    def queue_tool_turns(self, *items: Any) -> None:
        self._tool_turns.extend(items)

    def _next(self, queue: deque[Any], kind: str) -> Any:
        if not queue:
            raise AssertionError(f"FakeProvider ran out of scripted {kind} responses")
        item = queue.popleft()
        if isinstance(item, BaseException):
            raise item
        return item

    async def generate(self, messages: list[dict[str, Any]], **kw: Any) -> str:
        self.calls.append(
            {"method": "generate", "messages": copy.deepcopy(messages), "kw": dict(kw)}
        )
        item = self._next(self._generate, "generate")
        if callable(item):
            item = item(messages, **kw)
        if isinstance(item, BaseModel):
            return item.model_dump_json()
        if isinstance(item, dict):
            return json.dumps(item)
        return str(item)

    async def generate_structured(
        self, messages: list[dict[str, Any]], schema: type[BaseModel], **kw: Any
    ) -> BaseModel:
        self.calls.append(
            {
                "method": "generate_structured",
                "messages": copy.deepcopy(messages),
                "schema": schema.__name__,
                "kw": dict(kw),
            }
        )
        item = self._next(self._structured, "generate_structured")
        if callable(item):
            item = item(messages, schema, **kw)
        if isinstance(item, schema):
            return item
        if isinstance(item, BaseModel):
            return schema.model_validate(item.model_dump(mode="json"))
        if isinstance(item, dict):
            return schema.model_validate(item)
        raw = extract_json_text(str(item))
        return schema.model_validate_json(raw)

    async def generate_with_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        **kw: Any,
    ) -> ToolTurn:
        self.calls.append(
            {
                "method": "generate_with_tools",
                "messages": copy.deepcopy(messages),
                "tools": copy.deepcopy(tools),
                "kw": dict(kw),
            }
        )
        item = self._next(self._tool_turns, "generate_with_tools")
        if callable(item):
            item = item(messages, tools, **kw)
        if isinstance(item, ToolTurn):
            return item
        if isinstance(item, BaseModel):
            return ToolTurn(
                content=item.model_dump_json(),
                model=self.default_model,
                usage=LLMUsage(model=self.default_model),
            )
        if isinstance(item, dict):
            return ToolTurn(
                content=json.dumps(item),
                model=self.default_model,
                usage=LLMUsage(model=self.default_model),
            )
        return ToolTurn(
            content=str(item),
            model=self.default_model,
            usage=LLMUsage(model=self.default_model),
        )
