"""Live OpenRouter connectivity smoke check (uses synthetic prompts only).

Run from backend/:
    python -m app.ai.smoke
"""

from __future__ import annotations

import asyncio
import sys

from pydantic import BaseModel

from app.ai.config import load_config
from app.ai.errors import AIError
from app.ai.providers.openrouter import OpenRouterProvider


class _SmokeCheck(BaseModel):
    ok: bool
    note: str


_DUMMY_TOOL = [
    {
        "type": "function",
        "function": {
            "name": "ping_check",
            "description": "Return a synthetic pong value for connectivity verification.",
            "parameters": {
                "type": "object",
                "properties": {"label": {"type": "string"}},
                "required": ["label"],
            },
        },
    }
]


def _print_usage(label: str, provider: OpenRouterProvider) -> None:
    u = provider.last_usage
    if u is None:
        print(f"[{label}] no usage recorded")
        return
    print(
        f"[{label}] model={u.model} latency_ms={u.latency_ms} "
        f"in_tokens={u.input_tokens} out_tokens={u.output_tokens} "
        f"quota_remaining={provider.quota.remaining_today()}/{provider.quota.daily_budget}"
    )


async def _run() -> int:
    cfg = load_config()
    print("Config:", repr(cfg))
    provider = OpenRouterProvider(cfg)

    try:
        # 1. Plain chat (allow headroom for reasoning models)
        reply = await provider.generate(
            [
                {"role": "system", "content": "Reply with one word: READY."},
                {"role": "user", "content": "Synthetic smoke test."},
            ],
            max_tokens=512,
        )
        _print_usage("1.chat", provider)
        print("   reply:", reply[:80])

        # 2. Tiny structured JSON request
        parsed = await provider.generate_structured(
            [
                {"role": "system", "content": "Return ok=true and note='pong'."},
                {"role": "user", "content": "Run structured JSON check."},
            ],
            _SmokeCheck,
            max_tokens=512,
        )
        _print_usage("2.structured", provider)
        print("   parsed:", parsed.model_dump())

        # 3. Dummy tool call
        turn = await provider.generate_with_tools(
            [
                {
                    "role": "system",
                    "content": "Call the ping_check tool with label='smoke'.",
                },
                {"role": "user", "content": "Execute ping_check now."},
            ],
            _DUMMY_TOOL,
            max_tokens=512,
        )
        _print_usage("3.tool_call", provider)
        print(
            "   tool_calls:",
            [(tc.name, tc.arguments, tc.parse_error) for tc in turn.tool_calls],
        )
        if not turn.tool_calls:
            print("   content:", (turn.content or "")[:120])
    except AIError as exc:
        print(f"SMOKE FAILED ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 1

    print("Quota summary:", provider.quota.snapshot())
    return 0


def main() -> None:
    raise SystemExit(asyncio.run(_run()))


if __name__ == "__main__":
    main()
