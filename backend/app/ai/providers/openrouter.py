"""OpenRouter provider using AsyncOpenAI pointed strictly at OpenRouter free models."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import openai
from openai import AsyncOpenAI
from pydantic import BaseModel

from app.ai.config import AIConfig, model_capabilities, validate_free_model
from app.ai.errors import (
    AIOutputInvalid,
    AIProviderError,
    AIQuotaExhausted,
)
from app.ai.providers.base import (
    LLMUsage,
    ToolCallRequest,
    ToolTurn,
    extract_json_text,
    strip_reasoning,
)
from app.orchestration.diagnostics import current,note
from app.ai.quota import QuotaTracker
from app.ai.validation import parse_and_validate

log = logging.getLogger(__name__)

CACHE_SCHEMA_VERSION = "v2"


def _status_code(exc: BaseException) -> int | None:
    code = getattr(exc, "status_code", None)
    if isinstance(code, int):
        return code
    response = getattr(exc, "response", None)
    if response is not None:
        resp_code = getattr(response, "status_code", None)
        if isinstance(resp_code, int):
            return resp_code
    return None


def _is_quota_error(exc: BaseException) -> bool:
    if isinstance(exc, openai.RateLimitError):
        return True
    if _status_code(exc) == 429:
        return True
    msg = str(exc).lower()
    return "quota" in msg and "exceed" in msg


def _is_model_unavailable(exc: BaseException) -> bool:
    code = _status_code(exc)
    if code == 404:
        return True
    msg = str(exc).lower()
    if "no endpoints" in msg or "model not found" in msg:
        return True
    if code == 503:
        return any(
            token in msg
            for token in ("model", "unavailable", "no endpoints", "not found")
        )
    return False


def _is_retryable(exc: BaseException) -> bool:
    if isinstance(
        exc,
        (
            openai.APITimeoutError,
            openai.APIConnectionError,
            TimeoutError,
            ConnectionError,
        ),
    ):
        return True
    code = _status_code(exc)
    return code is not None and 500 <= code < 600


def _append_json_instruction(
    messages: list[dict[str, Any]], schema: type[BaseModel]
) -> list[dict[str, Any]]:
    schema_json = json.dumps(schema.model_json_schema(), separators=(",", ":"))
    instruction = (
        "Respond with ONLY a single valid JSON object matching this JSON Schema. "
        "Do not include markdown code fences, commentary, or reasoning outside the JSON.\n"
        f"Schema: {schema_json}"
    )
    updated = [dict(m) for m in messages]
    if updated and updated[0].get("role") == "system":
        updated[0]["content"] = f"{updated[0].get('content', '')}\n\n{instruction}"
    else:
        updated.insert(0, {"role": "system", "content": instruction})
    return updated


def _build_cache_key(
    *,
    model: str,
    prompt_version: str,
    messages: list[dict[str, Any]],
    params: dict[str, Any],
) -> str:
    """Content-based deterministic cache key including model ID & prompt version."""
    payload = {
        "cache_v": CACHE_SCHEMA_VERSION,
        "prompt_v": prompt_version,
        "model": model,
        "messages": messages,
        "params": params,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class OpenRouterProvider:
    """AsyncOpenAI-backed OpenRouter client with free-only guardrails and quota tracking."""

    def __init__(
        self,
        config: AIConfig,
        *,
        quota: QuotaTracker | None = None,
        client: Any | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
        jitter_fn: Callable[[float, float], float] = random.uniform,
    ) -> None:
        self.config = config
        self.quota = quota or QuotaTracker(
            daily_budget=config.daily_request_budget,
            requests_per_minute=config.requests_per_minute,
        )
        self._sleep = sleep_fn
        self._jitter = jitter_fn
        self._client = client
        self._unavailable_models: set[str] = set()
        self.last_usage: LLMUsage | None = None
        self.last_model_latencies: dict[str, list[int]] = {}

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = AsyncOpenAI(
                api_key=self.config.openrouter_api_key,
                base_url=self.config.openrouter_base_url,
                timeout=self.config.timeout,
                max_retries=0,  # retries handled here so quota counts every attempt
                default_headers={
                    "HTTP-Referer": self.config.app_referer,
                    "X-Title": self.config.app_title,
                },
            )
        return self._client

    def _cache_path(self, key: str) -> Path:
        return Path(self.config.dev_cache_dir) / f"{key}.json"

    def _read_cache(self, key: str) -> dict[str, Any] | None:
        if not self.config.dev_cache:
            return None
        path = self._cache_path(key)
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def _write_cache(self, key: str, data: dict[str, Any]) -> None:
        if not self.config.dev_cache:
            return
        try:
            path = self._cache_path(key)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def _record_usage(
        self,
        *,
        model: str,
        latency_ms: int,
        input_tokens: int | None,
        output_tokens: int | None,
        outcome: str,
    ) -> LLMUsage:
        usage = LLMUsage(
            model=model,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
        self.last_usage = usage
        self.last_model_latencies.setdefault(model, []).append(latency_ms)
        log.info(
            "openrouter_call model=%s latency_ms=%d in_tokens=%s out_tokens=%s outcome=%s",
            model,
            latency_ms,
            input_tokens,
            output_tokens,
            outcome,
        )
        return usage

    def _candidate_chain(self, requested: str | None) -> list[str]:
        """Build ordered deduplicated candidate list of allowlisted free models."""
        if requested:
            first = validate_free_model(requested, role="request model")
            raw_chain = [first, *self.config.models]
        else:
            raw_chain = list(self.config.models)
        chain = list(dict.fromkeys(validate_free_model(m) for m in raw_chain))
        viable = [m for m in chain if m not in self._unavailable_models]
        return viable or chain

    def _prepare_model_params(
        self,
        model: str,
        base_params: dict[str, Any],
        *,
        structured_schema: type[BaseModel] | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """Adjust response_format, max_tokens, and reasoning control per model caps."""
        caps = model_capabilities(model)
        params = dict(base_params)

        if "max_tokens" not in params and caps.get("max_output_tokens"):
            params["max_tokens"] = caps["max_output_tokens"]

        if caps.get("reasoning_control") and caps.get("extra_params"):
            extra_body = dict(params.get("extra_body") or {})
            for k, v in caps["extra_params"].items():
                extra_body.setdefault(k, v)
            params["extra_body"] = extra_body

        needs_prompt_json = False
        if structured_schema is not None:
            if caps.get("json_schema"):
                params["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": structured_schema.__name__,
                        "schema": structured_schema.model_json_schema(),
                        "strict": False,
                    },
                }
            elif caps.get("json_object"):
                params["response_format"] = {"type": "json_object"}
                needs_prompt_json = True
            else:
                params.pop("response_format", None)
                needs_prompt_json = True

        return params, needs_prompt_json

    async def _create_completion(
        self,
        *,
        model: str | None,
        messages: list[dict[str, Any]],
        extra_params: dict[str, Any] | None = None,
        structured_schema: type[BaseModel] | None = None,
        prompt_version: str = "1",
    ) -> tuple[Any, LLMUsage, str]:
        chain = self._candidate_chain(model)
        base_params = dict(extra_params or {})

        last_exc: Exception | None = None
        for idx, active_model in enumerate(chain):
            active_model = validate_free_model(active_model, role="request model")
            params, needs_prompt_json = self._prepare_model_params(
                active_model, base_params, structured_schema=structured_schema
            )
            prepared_messages = (
                _append_json_instruction(messages, structured_schema)
                if (structured_schema is not None and needs_prompt_json)
                else list(messages)
            )
            cache_key = _build_cache_key(
                model=active_model,
                prompt_version=prompt_version,
                messages=prepared_messages,
                params=params,
            )
            cached = self._read_cache(cache_key)
            if cached is not None and (
                (cached.get("content") or "").strip() or cached.get("tool_calls")
            ):
                usage = LLMUsage(
                    model=cached.get("model", active_model),
                    latency_ms=0,
                    input_tokens=cached.get("input_tokens"),
                    output_tokens=cached.get("output_tokens"),
                )
                self.last_usage = usage
                note("cache_hit")
                return cached, usage, active_model

            attempt = 0
            while True:
                trace = current.get()
                try:
                    await self.quota.acquire()
                except AIQuotaExhausted:
                    if trace:
                        trace.stopped = "quota_exhausted"
                    raise
                if trace:
                    trace.requests += 1
                    trace.retries += int(attempt > 0)
                    trace.switches += int(idx > 0 and attempt == 0)
                started = time.monotonic()
                try:
                    # SDK timeouts are per I/O phase. Also bound the whole request.
                    async with asyncio.timeout(self.config.timeout):
                        response = await self._get_client().chat.completions.create(
                            model=active_model,
                            messages=prepared_messages,
                            **params,
                        )
                except Exception as exc:
                    latency_ms = round((time.monotonic() - started) * 1000)
                    self._record_usage(
                        model=active_model,
                        latency_ms=latency_ms,
                        input_tokens=None,
                        output_tokens=None,
                        outcome=type(exc).__name__,
                    )
                    safe_msg = "upstream failure"

                    if isinstance(exc, (TimeoutError, openai.APITimeoutError)):
                        note("provider_timeout")
                    if _is_quota_error(exc):
                        if trace:
                            trace.stopped = "rate_limited"
                        raise AIQuotaExhausted(
                            f"OpenRouter free quota exhausted for {active_model}: {safe_msg}"
                        ) from None

                    if _is_model_unavailable(exc):
                        self._unavailable_models.add(active_model)
                        last_exc = AIProviderError(
                            f"OpenRouter model unavailable ({active_model}): {safe_msg}"
                        )
                        if idx + 1 < len(chain):
                            log.warning(
                                "openrouter_model_unavailable model=%s switching_to=%s",
                                active_model,
                                chain[idx + 1],
                            )
                            break  # try next model in ordered chain
                        raise last_exc from None

                    if _is_retryable(exc) and attempt < self.config.max_retries:
                        attempt += 1
                        delay = min(
                            16.0, (0.5 * (2 ** (attempt - 1))) + self._jitter(0.0, 0.25)
                        )
                        await self._sleep(delay)
                        continue

                    last_exc = AIProviderError(
                        f"OpenRouter request failed ({active_model}): {safe_msg}"
                    )
                    if idx + 1 < len(chain) and _status_code(exc) in {
                        500,
                        502,
                        503,
                        504,
                    }:
                        log.warning(
                            "openrouter_provider_error model=%s switching_to=%s",
                            active_model,
                            chain[idx + 1],
                        )
                        break
                    raise last_exc from None

                latency_ms = round((time.monotonic() - started) * 1000)
                resp_usage = getattr(response, "usage", None)
                in_tokens = (
                    getattr(resp_usage, "prompt_tokens", None) if resp_usage else None
                )
                out_tokens = (
                    getattr(resp_usage, "completion_tokens", None)
                    if resp_usage
                    else None
                )
                usage = self._record_usage(
                    model=active_model,
                    latency_ms=latency_ms,
                    input_tokens=in_tokens,
                    output_tokens=out_tokens,
                    outcome="ok",
                )
                if trace:
                    reported = getattr(response, "model", None)
                    if reported in self.config.models and reported not in trace.models:
                        trace.models.append(reported)
                    if in_tokens is not None:
                        trace.input_tokens = (trace.input_tokens or 0) + in_tokens
                    if out_tokens is not None:
                        trace.output_tokens = (trace.output_tokens or 0) + out_tokens
                normalized = self._normalize_response(response, active_model, usage)
                if (normalized.get("content") or "").strip() or normalized.get("tool_calls"):
                    self._write_cache(cache_key, normalized)
                return normalized, usage, active_model

        if last_exc is not None:
            raise last_exc
        raise AIProviderError("No available free OpenRouter models")

    @staticmethod
    def _normalize_response(
        response: Any, model: str, usage: LLMUsage
    ) -> dict[str, Any]:
        choices = getattr(response, "choices", None) or []
        if not choices:
            raise AIProviderError(f"OpenRouter returned empty choices for {model}")
        message = getattr(choices[0], "message", None)
        content = getattr(message, "content", None) if message is not None else None
        raw_calls = getattr(message, "tool_calls", None) or []
        tool_calls = []
        for idx, tc in enumerate(raw_calls):
            fn = getattr(tc, "function", None)
            tool_calls.append(
                {
                    "id": getattr(tc, "id", None) or f"call_{idx}",
                    "name": getattr(fn, "name", "") if fn is not None else "",
                    "raw_arguments": getattr(fn, "arguments", "{}") if fn is not None else "{}",
                }
            )
        return {
            "model": model,
            "content": content,
            "tool_calls": tool_calls,
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
        }

    async def generate(self, messages: list[dict[str, Any]], **kw: Any) -> str:
        model = kw.pop("model", None)
        prompt_version = str(kw.pop("prompt_version", "1"))
        extra: dict[str, Any] = {}
        for key in ("temperature", "max_tokens"):
            if key in kw and kw[key] is not None:
                extra[key] = kw[key]
        data, _, _ = await self._create_completion(
            model=model,
            messages=messages,
            extra_params=extra,
            prompt_version=prompt_version,
        )
        return strip_reasoning(data.get("content") or "")

    async def generate_structured(
        self, messages: list[dict[str, Any]], schema: type[BaseModel], **kw: Any
    ) -> BaseModel:
        model = kw.pop("model", None)
        prompt_version = str(kw.pop("prompt_version", "1"))
        extra: dict[str, Any] = {}
        for key in ("temperature", "max_tokens"):
            if key in kw and kw[key] is not None:
                extra[key] = kw[key]

        data, _, _ = await self._create_completion(
            model=model,
            messages=messages,
            extra_params=extra,
            structured_schema=schema,
            prompt_version=prompt_version,
        )
        raw_content = extract_json_text(data.get("content") or "")
        if not raw_content:
            raise AIOutputInvalid(f"Empty JSON output for {schema.__name__}")
        return parse_and_validate(raw_content, schema)

    async def generate_with_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        **kw: Any,
    ) -> ToolTurn:
        model = kw.pop("model", None)
        prompt_version = str(kw.pop("prompt_version", "1"))
        target_model = validate_free_model(
            model or self.config.primary_model, role="request model"
        )
        if not model_capabilities(target_model).get("tools"):
            raise AIProviderError(f"Model {target_model} does not support tool calling")

        extra: dict[str, Any] = {}
        if tools:
            extra["tools"] = tools
            extra["tool_choice"] = kw.pop("tool_choice", "auto")
        for key in ("temperature", "max_tokens"):
            if key in kw and kw[key] is not None:
                extra[key] = kw[key]

        data, usage, used_model = await self._create_completion(
            model=target_model,
            messages=messages,
            extra_params=extra,
            prompt_version=prompt_version,
        )
        parsed_calls: list[ToolCallRequest] = []
        for item in data.get("tool_calls") or []:
            raw_args = item.get("raw_arguments") or "{}"
            try:
                loaded = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                if not isinstance(loaded, dict):
                    raise ValueError("Tool arguments must be a JSON object")
                parsed_calls.append(
                    ToolCallRequest(
                        id=item["id"],
                        name=item["name"],
                        arguments=loaded,
                        raw_arguments=raw_args if isinstance(raw_args, str) else None,
                    )
                )
            except Exception as exc:
                parsed_calls.append(
                    ToolCallRequest(
                        id=item["id"],
                        name=item["name"],
                        arguments={},
                        raw_arguments=str(raw_args),
                        parse_error=str(exc),
                    )
                )

        content = data.get("content")
        cleaned_content = strip_reasoning(content) if content is not None else None
        return ToolTurn(
            content=cleaned_content,
            tool_calls=tuple(parsed_calls),
            model=used_model,
            usage=usage,
        )
