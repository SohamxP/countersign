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
            "Countersign inbox ingest failed",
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
        organization = organization_for(doc.sender)
        name = crm.sync(
            client.deal(deal_id), client.last_activity(deal_id), organization[:100]
        )["name"]
        link_parties(name, organization, contact_for(doc))
        return name
    finally:
        frappe.set_user(previous)


def organization_for(sender):
    """An existing CRM Organization whose website has the sender's domain, else a new one."""
    domain = sender.rsplit("@", 1)[-1].lower()
    for org in frappe.get_all("CRM Organization", fields=["name", "website"]):
        if org.website and domain in org.website.lower():
            return org.name
    label = domain.split(".")[0].replace("-", " ").title()
    if not frappe.db.exists("CRM Organization", label):
        frappe.get_doc(
            {
                "doctype": "CRM Organization",
                "organization_name": label,
                "website": domain,
            }
        ).insert(ignore_permissions=True)
    return label


def contact_for(doc):
    """The Contact with the sender's email, else a new one, named from the display name."""
    first, _, last = (doc.sender_full_name or doc.sender.split("@")[0]).partition(" ")
    name = frappe.db.get_value("Contact Email", {"email_id": doc.sender}, "parent")
    if name:
        contact = frappe.get_doc("Contact", name)
        if last and not contact.last_name and contact.first_name == first:
            contact.last_name = last
            contact.save(ignore_permissions=True)
        return contact
    contact = frappe.get_doc(
        {
            "doctype": "Contact",
            "first_name": first,
            "last_name": last,
            "email_ids": [{"email_id": doc.sender, "is_primary": 1}],
        }
    )
    return contact.insert(ignore_permissions=True)


def link_parties(deal_name, organization, contact):
    deal = frappe.get_doc(crm.DT, deal_name)
    deal.organization = organization
    org = frappe.get_doc("CRM Organization", organization)
    for field in (
        "website",
        "industry",
        "no_of_employees",
        "annual_revenue",
        "territory",
    ):
        if org.get(field):  # the deal is new; its defaults are placeholders
            deal.set(field, org.get(field))
    deal.email = contact.email_id
    deal.mobile_no = contact.mobile_no
    if not any(row.contact == contact.name for row in deal.contacts):
        deal.append("contacts", {"contact": contact.name, "is_primary": 1})
    deal.flags.ignore_version = True  # part of creating the deal, not a user edit
    deal.save(ignore_permissions=True)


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
