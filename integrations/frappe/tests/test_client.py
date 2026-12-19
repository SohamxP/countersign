import json
from unittest.mock import Mock

import pytest
from dealpilot_bridge.client import BridgeError, Client


def response(data, status=200):
    return Mock(status=status, read=Mock(return_value=json.dumps(data).encode()))


@pytest.fixture
def api():
    c = Client("https://example.test")
    c.connection = Mock()
    return c, c.connection.return_value


def test_session_and_poll(api):
    c, conn = api
    conn.getresponse.side_effect = [
        response(
            {"simulated": True, "access_token": "private", "token_type": "bearer"}, 201
        ),
        response(
            {
                "job_id": "j",
                "status": "completed",
                "activity": [{"summary": "ok", "prompt": "secret"}],
                "secret": "no",
            }
        ),
    ]
    c.start("invite")
    assert conn.request.call_args.kwargs["headers"]["X-Demo-Key"] == "invite"
    assert c.job("j") == {
        "job_id": "j",
        "status": "completed",
        "activity": [{"summary": "ok"}],
    }
    headers = conn.request.call_args.kwargs["headers"]
    assert headers["Authorization"] == "Bearer private" and "X-Demo-Key" not in headers


@pytest.mark.parametrize(
    "origin", ["http://example.test", "https://user@host", "https://host/path"]
)
def test_require_https(origin):
    with pytest.raises(BridgeError):
        Client(origin)


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_no_mutation_retry(api, decision):
    c, conn = api
    c.token = "secret"
    current = {
        "id": "d",
        "simulated": True,
        "state_version": 2,
        "campaign_terms": {},
        "messages": [],
        "offers": [],
        "actions": [
            {"id": "a", "deal_version": 2, "status": "pending", "proposal": {}}
        ],
    }
    conn.getresponse.side_effect = [
        response(current),
        response(current),
        TimeoutError("secret"),
    ]
    with pytest.raises(BridgeError, match="stale"):
        c.decide("d", "a", 1, decision)
    with pytest.raises(BridgeError, match="Outcome unknown") as err:
        c.decide("d", "a", 2, decision)
    assert "secret" not in str(err.value)
    assert [r.args[0] for r in conn.request.call_args_list] == ["GET", "GET", "POST"]
    assert conn.request.call_args.args[1] == f"/api/actions/a/{decision}"


def test_safe_failure(api):
    c, conn = api
    c.token = "secret"
    conn.getresponse.return_value = response({"detail": "secret"}, 503)
    with pytest.raises(BridgeError, match="unavailable"):
        c.job("j")
    assert conn.request.call_count == 2
    with pytest.raises(BridgeError):
        c.job("../../api")
    assert conn.request.call_count == 2
