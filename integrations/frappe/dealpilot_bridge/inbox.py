"""Email received by the configured CRM inbox -> DealPilot ingest -> linked CRM Deal."""

import hashlib
import html
import time
from datetime import timezone
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import get_datetime, get_system_timezone, strip_html

from . import api, crm


def received(doc, method=None):
    inbox = frappe.conf.get("dealpilot_inbox")
    if (
        not inbox
        or doc.email_account != inbox
        or doc.communication_type != "Communication"
        or doc.communication_medium != "Email"
        or doc.sent_or_received != "Received"
        or doc.reference_doctype == crm.DT
    ):
        return
    try:
        deal = ingest(doc)
        doc.db_set({"reference_doctype": crm.DT, "reference_name": deal})
    except Exception:  # noqa: BLE001 - keep the email even when DealPilot is down
        frappe.log_error(
            "DealPilot inbox ingest failed",
            message="Check local configuration and job status before retrying.",
            reference_doctype=doc.doctype,
            reference_name=doc.name,
        )


def ingest(doc):
    api.require_local_api()
    user = frappe.conf.get("dealpilot_inbox_user", "Administrator")
    previous = frappe.session.user
    frappe.set_user(user)
    try:
        if not api.MANAGERS.intersection(frappe.get_roles(user)):
            raise api.BridgeError("Inbox manager required")
        client, slot = api.client_for(user)
        api.ensure_session(client, slot)
        job = client.enqueue("ingest", data=event(doc))
        wait(client, job["job_id"])
        deal_id = job["deal_id"]
        brand = doc.sender_full_name or doc.sender.split("@")[-1]
        return crm.sync(
            client.deal(deal_id), client.last_activity(deal_id), brand[:100]
        )["name"]
    finally:
        frappe.set_user(previous)


def event(doc):
    key = doc.message_id or doc.name
    return {
        "event_id": "crm-" + hashlib.sha256(key.encode()).hexdigest()[:32],
        "sender": doc.sender,
        "subject": doc.subject or "(no subject)",
        "body": text(doc),
        "received_at": utc(doc.communication_date),
    }


def text(doc):
    plain = doc.get("text_content") or html.unescape(strip_html(doc.content or ""))
    return " ".join(plain.split())


def utc(value):
    local = get_datetime(value).replace(tzinfo=ZoneInfo(get_system_timezone()))
    return local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def wait(client, job_id, attempts=30):
    for _ in range(attempts):
        status = client.job(job_id)["status"]
        if status == "completed":
            return
        if status == "failed":
            raise api.BridgeError("Inbox job failed")
        time.sleep(1)
    raise api.BridgeError("Inbox job timed out")


def pull():
    """Fetch the DealPilot inbox now: bench --site <site> execute dealpilot_bridge.inbox.pull"""
    frappe.get_doc("Email Account", frappe.conf.dealpilot_inbox).receive()
    frappe.db.commit()
