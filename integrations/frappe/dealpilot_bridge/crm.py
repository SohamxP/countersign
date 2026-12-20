"""Read-only snapshot. No CRM event ever calls DealPilot."""

from contextvars import ContextVar

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

DT = "CRM Deal"
PREFIX = "custom_dealpilot_"
FIELDS = {
    "id": "Deal ID",
    "brand": "Brand (CRM label)",
    "creator": "Creator ID",
    "gross": "Gross amount",
    "currency": "Currency",
    "state": "State",
    "version": "State version",
    "offer": "Current offer",
    "approval": "Latest decision",
    "stalled_at": "Stalled since",
    "activity": "Last activity",
}
_syncing = ContextVar("dealpilot_sync", default=None)


REVIEW_SCRIPT = """class CRMDeal {
  onRender() {
    if (!this.doc.custom_dealpilot_id) return
    this.actions = [
      ...(this.actions || []).filter(action => !action.dealpilot),
      { dealpilot: true, label: __('Sync from Countersign'), icon: 'lucide-refresh-cw', onClick: () => this.sync() },
      { dealpilot: true, label: __('Review in Countersign'), icon: 'lucide-external-link', primary: true, onClick: () => this.review() },
    ]
  }
  async sync() {
    try {
      await this.call('dealpilot_bridge.api.start_session')
      await this.call('dealpilot_bridge.api.sync', { deal_id: this.doc.custom_dealpilot_id })
      window.location.reload()
    } catch (error) {
      this.toast.error(__('Countersign is unavailable. Try again.'))
    }
  }
  async review() {
    const tab = window.open('', '_blank')
    try {
      await this.call('dealpilot_bridge.api.start_session')
      const { url } = await this.call('dealpilot_bridge.api.portal_link', { deal_id: this.doc.custom_dealpilot_id })
      if (!url) throw new Error()
      if (!tab) return window.location.assign(url)
      tab.opener = null
      tab.location = url
    } catch (error) {
      tab?.close()
      this.toast.error(__('Countersign is unavailable. Try again.'))
    }
  }
}
"""


def install():
    install_review_button()
    fields = []
    for key, label in FIELDS.items():
        fields.append(
            {
                "fieldname": PREFIX + key,
                "label": "Countersign " + label,
                "fieldtype": "Int" if key == "version" else "Data",
                "insert_after": fields[-1]["fieldname"] if fields else "status",
                "read_only": 1,
                "no_copy": 1,
                "unique": int(key == "id"),
            }
        )
    create_custom_fields({DT: fields})


def install_review_button():
    name = "DealPilot Review"
    doc = (
        frappe.get_doc("CRM Form Script", name)
        if frappe.db.exists("CRM Form Script", name)
        else frappe.new_doc("CRM Form Script")
    )
    doc.update(
        {"name": name, "dt": DT, "view": "Form", "enabled": 1, "script": REVIEW_SCRIPT}
    )
    doc.save(ignore_permissions=True) if not doc.is_new() else doc.insert(
        ignore_permissions=True
    )


def permission(doc, user=None, **kwargs):
    """Only the owner, or Administrator, may open a DealPilot deal. Frappe reads a falsy result as a denial."""
    user = user or frappe.session.user
    return not doc.get(PREFIX + "id") or user in (doc.owner, "Administrator")


def condition(user=None, **kwargs):
    user = user or frappe.session.user
    if user == "Administrator":
        return ""
    return f"(COALESCE(`tabCRM Deal`.`custom_dealpilot_id`, '') = '' OR `tabCRM Deal`.`owner` = {frappe.db.escape(user)})"


def guard(doc, method=None):
    if _syncing.get() is doc:
        return
    old = doc.get_doc_before_save()
    if not (doc.get(PREFIX + "id") or (old and old.get(PREFIX + "id"))):
        return
    if not old or any(
        doc.get(k) != old.get(k)
        for k in ["status", "owner", *(PREFIX + k for k in FIELDS)]
    ):
        frappe.throw("Refresh linked fields and stage through Countersign.")


def snapshot(data, activity):
    terms = data["campaign_terms"]
    offer = max(data["offers"], key=lambda o: o["version"], default=None)
    if offer and offer["status"] not in ("confirmed", "proposed"):
        offer = None
    action = data["actions"][-1] if data["actions"] else None
    state = data["state"]
    stage = "Qualification"
    if state in ("CONFIRMED", "COMPLETED") and offer and offer["status"] == "confirmed":
        stage = "Won"
    elif (
        action
        and action["status"] == "pending"
        and action["proposal"]["action"] == "confirm"
    ):
        stage = "Ready to Close"
    elif state in (
        "NEGOTIATING",
        "AWAITING_CREATOR",
        "AWAITING_BRAND",
        "PENDING_APPROVAL",
    ):
        stage = "Negotiation"
    fields = {
        "id": data["id"],
        "creator": data["creator_id"],
        "state": state,
        "version": data["state_version"],
        "gross": offer["amount"] if offer else terms.get("budget"),
        "currency": offer["currency"] if offer else terms.get("currency"),
        "offer": f"v{offer['version']} {offer['amount']} {offer['currency']} ({offer['status']})"
        if offer
        else None,
        "approval": action["status"] if action else None,
        "stalled_at": data["stalled_at"],
        "activity": activity,
    }
    value = {"deal_value": fields["gross"], "currency": fields["currency"]}
    return {"status": stage, **value, **{PREFIX + k: v for k, v in fields.items()}}


def sync(data, activity, brand):
    name = frappe.db.get_value(DT, {PREFIX + "id": data["id"]}, "name")
    doc = frappe.get_doc(DT, name) if name else frappe.new_doc(DT)
    if name:
        if doc.owner != frappe.session.user:
            frappe.throw("Unavailable")
        doc.check_permission("write")
        if doc.get(PREFIX + "version") > data["state_version"]:
            frappe.throw("Stale snapshot")
    if brand is not None:
        if (
            not isinstance(brand, str)
            or not 0 < len(brand.strip()) <= 100
            or any(c in brand for c in "<>")
        ):
            frappe.throw("Invalid brand")
        doc.set(PREFIX + "brand", brand.strip())
    doc.update(snapshot(data, activity))
    marker = _syncing.set(doc)
    try:
        doc.save()
    finally:
        _syncing.reset(marker)
    return {"name": doc.name, "state": data["state"], "version": data["state_version"]}
