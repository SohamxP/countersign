import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.orchestration import dispatch
from app.orchestration.adapters import Gateway
from app.schemas.contracts import EmailAnalysis, Interpretation
from app.tools.readonly import ToolSnapshot


class Sessions:
    active = False

    @asynccontextmanager
    async def begin(self):
        assert not self.active
        self.active = True
        try:
            yield object()
        finally:
            self.active = False


def inputs(state, sender, version=5):
    row = SimpleNamespace(
        id="deal", workspace_id="demo", state=state, state_version=version
    )
    message = SimpleNamespace(
        event_id="event",
        sender_role=sender,
        direction="incoming",
        sender="brand@example.test",
        subject="Fitness campaign",
        content="We offer USD 6000.",
        occurred_at=datetime(2026, 12, 19, tzinfo=timezone.utc),
    )
    job = SimpleNamespace(
        deal_id="deal", workspace_id="demo",
        payload={"version": 5, "message_id": "message"},
    )
    return row, message, job


def test_email_dispatch_releases_transaction(monkeypatch):
    sessions = Sessions()
    row, message, job = inputs("RECEIVED", "brand")
    rows = iter((row, message))

    async def fetch(*args):
        assert sessions.active
        return next(rows)

    async def analyze_email(event):
        assert not sessions.active
        assert event.sender == message.sender
        assert event.subject == message.subject
        assert event.received_at == message.occurred_at
        return {
            "classification": "sponsorship",
            "campaign_terms": {"budget": "6000", "currency": "USD"},
            "evidence": [
                {"field": "budget", "source_event_id": "event", "excerpt": "6000"}
            ],
            "risks": [],
            "missing_fields": [],
        }

    monkeypatch.setattr(dispatch, "fetch", fetch)
    result = asyncio.run(dispatch.dispatch_message(
        sessions, job, Gateway(SimpleNamespace(analyze_email=analyze_email))
    ))
    assert isinstance(result, EmailAnalysis)
    assert result.campaign_terms.budget == 6000


def test_reply_dispatch_releases_transaction(monkeypatch):
    sessions = Sessions()
    row, message, job = inputs("NEGOTIATING", "creator")
    rows = iter((row, message))

    async def fetch(*args):
        assert sessions.active
        return next(rows)

    async def snapshot(db, row):
        assert sessions.active
        return ToolSnapshot(
            context={
                "state": "NEGOTIATING", "state_version": 5,
                "creator": None,
                "deal": {"terms": {"budget": "6000", "currency": "USD"}},
                "permitted_recipients": ["brand"],
            },
            history=[],
        )

    async def interpret_response(event, context):
        assert not sessions.active
        assert event.sender_role == "creator"
        assert context.deal_id == "deal"
        assert context.state_version == 5
        assert context.campaign_terms.budget == 6000
        return {"intent": "object", "terms": {}, "summary": "Needs discussion"}

    monkeypatch.setattr(dispatch, "fetch", fetch)
    monkeypatch.setattr(dispatch, "_snapshot", snapshot)
    result = asyncio.run(dispatch.dispatch_message(
        sessions, job, Gateway(SimpleNamespace(interpret_response=interpret_response))
    ))
    assert isinstance(result, Interpretation)
    assert result.intent == "object"


def test_stale_version_skips_inference(monkeypatch):
    sessions = Sessions()
    row, _, job = inputs("RECEIVED", "brand", version=6)

    async def fetch(*args):
        return row

    monkeypatch.setattr(dispatch, "fetch", fetch)
    result = asyncio.run(
        dispatch.dispatch_message(sessions, job, Gateway(SimpleNamespace()))
    )
    assert result is None


def test_nonincoming_message_rejected(monkeypatch):
    sessions = Sessions()
    row, message, job = inputs("NEGOTIATING", "creator")
    message.direction = "outgoing"
    rows = iter((row, message))

    async def fetch(*args):
        return next(rows)

    monkeypatch.setattr(dispatch, "fetch", fetch)
    with pytest.raises(ValueError, match="Incoming message unavailable"):
        asyncio.run(
            dispatch.dispatch_message(sessions, job, Gateway(SimpleNamespace()))
        )
