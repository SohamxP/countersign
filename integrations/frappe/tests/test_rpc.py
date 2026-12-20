"""Run the actual RPC handlers against an in-memory Frappe facade and mock HTTP."""

import importlib
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_client import response


class Doc(dict):
    owner = "manager"
    name = "crm-1"

    def save(self):
        self.persist(self)

    def set(self, k, v):
        self[k] = v

    def check_permission(self, permission):
        assert permission == "write"


@pytest.fixture
def bridge(monkeypatch):
    monkeypatch.setenv("DEALPILOT_URL", "https://example.test")
    monkeypatch.setenv("DEALPILOT_DEMO_KEY", "private-key")
    f = Mock(session=SimpleNamespace(user="manager"))
    f.whitelist = lambda methods: lambda fn: fn if methods == ["POST"] else None
    f.get_roles.return_value = ["Sales Manager"]
    f.has_permission.return_value = True
    f.throw.side_effect = ValueError("private database exception")
    vault = {}
    pwd = SimpleNamespace(
        get_decrypted_password=lambda dt, k, **kw: vault.get(k),
        set_encrypted_password=lambda dt, k, v: vault.update({k: v}),
    )
    for name, module in {
        "frappe": f,
        "frappe.utils.password": pwd,
        "frappe.custom.doctype.custom_field.custom_field": Mock(),
    }.items():
        monkeypatch.setitem(sys.modules, name, module)
    docs = {}

    def create(dt):
        doc = Doc()
        doc.persist = lambda obj: docs.update({obj["custom_dealpilot_id"]: obj})
        return doc

    f.new_doc.side_effect = create
    f.get_doc.side_effect = lambda dt, name: next(
        d for d in docs.values() if d.name == name
    )
    f.db.get_value.side_effect = lambda dt, filters, *a, **kw: (
        "created"
        if dt == "User"
        else ("crm-1" if filters["custom_dealpilot_id"] in docs else None)
    )
    api = importlib.import_module("dealpilot_bridge.api")
    conn = Mock()
    monkeypatch.setattr(
        "dealpilot_bridge.client.HTTPSConnection", Mock(return_value=conn)
    )
    yield api, f, conn, docs
    for name in ("api", "crm"):
        sys.modules.pop("dealpilot_bridge." + name, None)
        delattr(sys.modules["dealpilot_bridge"], name)


def session(token="secret"):
    return response({"simulated": True, "token_type": "bearer", "access_token": token})


def deal():
    return {
        "id": "d",
        "state": "PENDING_APPROVAL",
        "state_version": 4,
        "creator_id": "c",
        "simulated": True,
        "stalled_at": None,
        "campaign_terms": {"budget": "6000.00", "currency": "USD"},
        "messages": [],
        "offers": [],
        "actions": [
            {
                "id": "a",
                "status": "pending",
                "deal_version": 4,
                "proposal": {"action": "confirm"},
            }
        ],
    }


def test_permissions_and_workspace(bridge):
    api, f, conn, _ = bridge
    f.session.user = "Guest"
    assert "error" in api.start_session()
    f.session.user = "manager"
    f.get_roles.return_value = ["Sales User"]
    assert "error" in api.approve("d", "a", 4)
    f.has_permission.return_value = False
    assert "error" in api.start_session()
    conn.request.assert_not_called()
    f.has_permission.return_value = True
    conn.getresponse.side_effect = [
        session(),
        session("second"),
        response({"detail": "private-key"}, 404),
        response(deal()),
    ]
    assert api.start_session() == api.start_session() == {"ready": True}
    assert conn.request.call_count == 1
    f.session.user = "other"
    assert "error" in api.details("d")
    api.start_session()
    result = api.details("d")
    assert "error" in result and "private" not in str(result)
    assert conn.request.call_args.kwargs["headers"]["Authorization"] == "Bearer second"
    f.session.user = "manager"
    assert api.details("d")["id"] == "d"
    assert conn.request.call_args.kwargs["headers"]["Authorization"] == "Bearer secret"


def test_sync_then_confirm(bridge):
    api, _f, conn, docs = bridge
    done = deal()
    done.update(
        state="CONFIRMED",
        state_version=5,
        offers=[
            {
                "version": 2,
                "status": "confirmed",
                "amount": "6500.00",
                "currency": "USD",
            }
        ],
    )
    done["actions"][0]["status"] = "approved"
    page = response([{"id": "d", "last_activity": "today"}])
    conn.getresponse.side_effect = [
        session(),
        response(deal()),
        page,
        response(done),
        page,
        response(deal()),
        page,
    ]
    api.start_session()
    first = api.sync("d", "Example")
    assert docs["d"]["status"] == "Ready to Close"
    assert api.sync("d")["name"] == first["name"]
    assert len(docs) == 1
    doc = docs["d"]
    assert doc["status"] == "Won" and doc["custom_dealpilot_gross"] == "6500.00"
    assert doc["custom_dealpilot_brand"] == "Example"
    assert doc["custom_dealpilot_activity"] == "today"
    assert api.crm.permission(doc, user="other") is False
    assert api.crm.permission(doc, user=doc.owner) is True
    assert api.crm.permission(doc, user="Administrator") is True
    assert api.crm.condition(user="Administrator") == ""
    assert "owner" in api.crm.condition(user="other")
    result = api.sync("d")
    assert "error" in result and "private" not in str(result)
    assert doc["custom_dealpilot_version"] == 5
    doc.get_doc_before_save = lambda: dict(doc, status="Negotiation")
    with pytest.raises(ValueError):
        api.crm.guard(doc)


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_manager_decision_and_race(bridge, decision):
    api, _f, conn, _ = bridge
    status = decision + "d" if decision == "approve" else "rejected"
    conn.getresponse.side_effect = [
        session(),
        response(deal()),
        response({"status": status, "id": "a", "token": "secret"}),
        response(deal()),
        response({"detail": "secret"}, 409),
    ]
    api.start_session()
    invoke = getattr(api, decision)
    assert invoke("d", "a", "4") == {"id": "a", "status": status}
    assert "stale" in invoke("d", "a", 4)["error"]
    assert conn.request.call_count == 5


@pytest.mark.parametrize("role", ["brand", "creator"])
def test_simulated_reply(bridge, role):
    api, _f, conn, _ = bridge
    conn.getresponse.side_effect = [
        session(),
        response({"job_id": "j", "status": "queued", "secret": "secret"}, 202),
    ]
    api.start_session()
    event = {
        "event_id": "reply",
        "body": "test",
        "sender_role": role,
        "received_at": "2026-12-19T00:00:00Z",
    }
    assert api.reply("d", event) == {"job_id": "j", "status": "queued"}
    assert "error" in api.reply("d", dict(event, workspace_id="another"))
    assert conn.request.call_count == 2


@pytest.fixture
def local(bridge, monkeypatch):
    from datetime import datetime

    _, f, conn, _ = bridge
    monkeypatch.setenv("DEALPILOT_URL", "http://127.0.0.1:8000")
    monkeypatch.setenv("DEALPILOT_PORTAL_URL", "http://localhost:5173")
    monkeypatch.setattr(
        "dealpilot_bridge.client.HTTPConnection", Mock(return_value=conn)
    )
    monkeypatch.setitem(
        sys.modules,
        "frappe.utils",
        SimpleNamespace(
            get_datetime=datetime.fromisoformat,
            get_system_timezone=lambda: "America/Chicago",
            strip_html=lambda s: s.replace("<p>", "").replace("</p>", ""),
        ),
    )
    f.conf = {"dealpilot_inbox": "Demo", "dealpilot_inbox_user": "manager"}
    f.set_user.side_effect = lambda user: setattr(f.session, "user", user)
    inbox = importlib.import_module("dealpilot_bridge.inbox")
    doc = SimpleNamespace(
        email_account="Demo",
        communication_medium="Email",
        communication_type="Communication",
        sent_or_received="Received",
        reference_doctype=None,
        doctype="Communication",
        sender="brand@example.test",
        sender_full_name="Brand",
        message_id="<mail-1>",
        name="message",
        subject="Campaign",
        communication_date="2026-12-19 12:00:00",
        content="<p>Hello &amp;   welcome</p>",
        get=lambda k: None,
        db_set=Mock(),
    )
    yield inbox, doc
    sys.modules.pop("dealpilot_bridge.inbox")
    delattr(sys.modules["dealpilot_bridge"], "inbox")


def test_portal_link(bridge, local, monkeypatch):
    api, f, conn, _ = bridge
    assert "error" in api.portal_link("d")
    token = "x" * 43
    conn.getresponse.side_effect = [session(token), response(deal()), response({}, 404)]
    api.start_session()
    assert api.portal_link("d") == {
        "url": f"http://localhost:5173/deals/d#token={token}"
    }
    assert "error" in api.portal_link("foreign")
    assert "error" in api.portal_link("../d")
    f.get_roles.return_value = ["Sales User"]
    assert "error" in api.portal_link("d")
    assert f.local.response.http_status_code == 403
    f.get_roles.return_value = ["Sales Manager"]
    f.session.user = "other"
    assert "error" in api.portal_link("d")
    f.session.user = "manager"
    monkeypatch.setenv("DEALPILOT_PORTAL_URL", "http://localhost:5173@other.test")
    assert "error" in api.portal_link("d")
    assert conn.request.call_count == 3


@pytest.mark.parametrize(
    "field,value",
    [
        ("email_account", "Other"),
        ("sent_or_received", "Sent"),
        ("communication_medium", "Phone"),
        ("communication_type", "Comment"),
        ("reference_doctype", "CRM Deal"),
    ],
)
def test_inbox_filter(bridge, local, field, value):
    inbox, doc = local
    setattr(doc, field, value)
    inbox.received(doc)
    bridge[2].request.assert_not_called()
    doc.db_set.assert_not_called()


def test_inbox_redelivery(bridge, local, monkeypatch):
    import json

    inbox, doc = local
    linked = []
    monkeypatch.setattr(inbox, "organization_for", lambda sender: "Example")
    monkeypatch.setattr(inbox, "contact_for", lambda doc: "contact")
    monkeypatch.setattr(inbox, "link_parties", lambda *args: linked.append(args))
    _, f, conn, docs = bridge
    f.session.user = "fetcher"
    conn.getresponse.side_effect = [session()] + [
        response({"job_id": "j", "deal_id": "d"}),
        response({"status": "completed", "activity": []}),
        response(deal()),
        response([]),
    ] * 2
    for doc.name in ["first", "retry"]:
        inbox.received(doc)
        assert f.session.user == "fetcher"
    events = [
        json.loads(c.kwargs["body"])
        for c in conn.request.call_args_list
        if c.args[1] == "/api/inbox/ingest"
    ]
    assert len(events) == 2 and events[0] == events[1]
    assert events[0]["body"] == "Hello & welcome"
    assert events[0]["received_at"] == "2026-12-19T18:00:00Z"
    assert list(docs) == ["d"]
    assert linked == [("crm-1", "Example", "contact")] * 2
    doc.db_set.assert_called_with(
        {"reference_doctype": "CRM Deal", "reference_name": "crm-1"}
    )
    doc.message_id = None
    doc.get = lambda key: " plain   text "
    assert inbox.event(doc)["body"] == "plain text"
    assert inbox.event(doc)["event_id"] != events[0]["event_id"]


@pytest.mark.parametrize("status", ["failed", "running"])
def test_inbox_no_premature_link(bridge, local, monkeypatch, status):
    inbox, doc = local
    _, f, conn, docs = bridge
    f.session.user = "fetcher"
    monkeypatch.setattr(inbox.time, "sleep", lambda _: None)
    conn.getresponse.side_effect = [
        session(),
        response({"job_id": "j", "deal_id": "d"}),
    ] + [response({"status": status, "activity": []})] * 30
    inbox.received(doc)
    assert not docs and f.session.user == "fetcher"
    doc.db_set.assert_not_called()
    f.log_error.assert_called_once()
    assert conn.request.call_count == (3 if status == "failed" else 32)


def test_inbox_rejects_remote_and_nonmanager(bridge, local, monkeypatch):
    inbox, doc = local
    _, f, conn, _ = bridge
    f.get_roles.return_value = ["Sales User"]
    inbox.received(doc)
    f.get_roles.return_value = ["Sales Manager"]
    monkeypatch.setenv("DEALPILOT_URL", "https://example.test")
    inbox.received(doc)
    conn.request.assert_not_called()
    assert f.log_error.call_count == 2
