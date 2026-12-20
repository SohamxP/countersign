"""POST via /api/method/dealpilot_bridge.api.<operation>."""

import hashlib
import json
import os
from functools import wraps

import frappe
from frappe.utils.password import get_decrypted_password, set_encrypted_password

from . import crm
from .client import BridgeError, Client, identifier

MANAGERS = {"System Manager", "Sales Manager"}
STORE = "DealPilot Session"


def rpc(fn):
    @wraps(fn)
    def dispatch(*args, **kwargs):
        trace = None
        try:
            user = frappe.session.user
            roles = (
                MANAGERS
                if fn.__name__ in ("approve", "reject")
                else MANAGERS | {"Sales User"}
            )
            if (
                user == "Guest"
                or not roles.intersection(frappe.get_roles(user))
                or not frappe.has_permission(crm.DT, "write")
            ):
                raise BridgeError("DealPilot access denied")
            client, slot = client_for(user)
            if fn.__name__ == "start_session":
                return fn(client, slot)
            return fn(client, *args, **kwargs)
        except BridgeError as error:
            message = str(error)
        except Exception:  # noqa: BLE001 - never expose Frappe or transport details
            message = "Bridge request failed. Refresh before repeating a change."
            trace = frappe.get_traceback()
        frappe.db.rollback()
        if trace:
            frappe.log_error("DealPilot bridge request failed", trace)
        frappe.clear_messages()
        frappe.local.response.http_status_code = (
            403 if message == "DealPilot access denied" else 400
        )
        return {"error": message}

    return frappe.whitelist(methods=["POST"])(dispatch)


def client_for(user):
    origin = os.environ["DEALPILOT_URL"].rstrip("/")
    creation = frappe.db.get_value("User", user, "creation", for_update=True)
    slot = hashlib.sha256(f"{origin}|{user}|{creation}".encode()).hexdigest()
    return Client(
        origin, get_decrypted_password(STORE, slot, raise_exception=False)
    ), slot


def ensure_session(client, slot):
    if not client.token:
        set_encrypted_password(
            STORE, slot, client.start(os.environ.get("DEALPILOT_DEMO_KEY"))
        )


@rpc
def start_session(client, slot):
    ensure_session(client, slot)
    return {"ready": True}


@rpc
def portal_link(client, deal_id):
    """Hand the manager's workspace to the portal in a URL fragment, never a query."""
    if not client.token:
        raise BridgeError("Start a DealPilot session first")
    portal = os.environ.get("DEALPILOT_PORTAL_URL", os.environ["DEALPILOT_URL"]).rstrip(
        "/"
    )
    return {"url": f"{portal}/deals/{identifier(deal_id)}#token={client.token}"}


def parse(event):
    return json.loads(event) if isinstance(event, str) else event


@rpc
def ingest(client, event):
    return client.enqueue("ingest", data=parse(event))


@rpc
def reply(client, deal_id, event):
    return client.enqueue("reply", deal_id, parse(event))


@rpc
def negotiate(client, deal_id):
    return client.enqueue("negotiate", deal_id)


@rpc
def recover(client, deal_id):
    return client.enqueue("recover", deal_id)


@rpc
def poll(client, job_id):
    return client.job(job_id)


@rpc
def details(client, deal_id):
    return client.deal(deal_id)


@rpc
def matches(client, deal_id):
    return client.matches(deal_id)


@rpc
def sync(client, deal_id, brand_name=None):
    return crm.sync(client.deal(deal_id), client.last_activity(deal_id), brand_name)


@rpc
def approve(client, deal_id, action_id, version, notes=None):
    return client.decide(deal_id, action_id, parse(version), "approve", notes)


@rpc
def reject(client, deal_id, action_id, version, notes=None):
    return client.decide(deal_id, action_id, parse(version), "reject", notes)
