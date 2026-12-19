import asyncio
from types import SimpleNamespace

import pytest
from app.orchestration.adapters import Gateway
from app.tools.readonly import ToolSnapshot
from pydantic import ValidationError


def snapshot():
    return ToolSnapshot(
        context={
            "state": "NEGOTIATING",
            "state_version": 5,
            "creator": None,
            "deal": {"terms": {"budget": 6000, "currency": "USD"}},
            "permitted_recipients": ["brand"],
        },
        history=[],
    )


def test_tool_limit():
    async def negotiate(context, tools):
        assert context.state_version == 5
        assert context.deal_id == "deal"
        for _ in range(7):
            assert tools("get_deal_terms", {})["budget"] == "6000"

    gateway = Gateway(SimpleNamespace(negotiate=negotiate))
    with pytest.raises(ValueError, match="limit"):
        asyncio.run(gateway.propose("deal", snapshot()))


def test_adapter_cannot_confirm():
    async def negotiate(context, tools):
        return {"action": "confirm", "requires_approval": False}

    with pytest.raises(ValidationError):
        asyncio.run(
            Gateway(SimpleNamespace(negotiate=negotiate)).propose("deal", snapshot())
        )


def test_deadline():
    async def slow(context, tools):
        await asyncio.sleep(1)

    with pytest.raises(TimeoutError):
        asyncio.run(
            Gateway(SimpleNamespace(recover_deal=slow), timeout=0.01).propose(
                "deal", snapshot(), recovery=True
            )
        )


def test_parallel_cap():
    active = peak = 0

    async def negotiate(context, tools):
        nonlocal active, peak
        active += 1
        peak = max(active, peak)
        await asyncio.sleep(0.01)
        active -= 1
        return {
            "action": "clarify",
            "recipient": "brand",
            "requires_approval": True,
            "reason": "Missing terms",
            "draft_message": "Deadline?",
        }

    async def run():
        gateway = Gateway(SimpleNamespace(negotiate=negotiate))
        await asyncio.gather(*(gateway.propose(str(i), snapshot()) for i in range(6)))

    asyncio.run(run())
    assert peak == 2
