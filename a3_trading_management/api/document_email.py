"""Email a document with its PDF from the portal's document viewer.

`get_email_draft` pre-fills the pop-up (recipient from the party's contact, subject
and body from the doctype's default Email Template); `send_document_email` sends it
through Frappe's own Communication flow, so the email is logged on the document's
timeline exactly as one sent from Desk.
"""

import frappe
from frappe import _
from frappe.utils import validate_email_address

# doctype -> (party type, party field, fallback name field)
EMAILABLE = {
	"Quotation": (None, "party_name", "customer_name"),
	"Sales Order": ("Customer", "customer", "customer_name"),
	"Delivery Note": ("Customer", "customer", "customer_name"),
	"Sales Invoice": ("Customer", "customer", "customer_name"),
	"Purchase Order": ("Supplier", "supplier", "supplier_name"),
	"Purchase Receipt": ("Supplier", "supplier", "supplier_name"),
	"Purchase Invoice": ("Supplier", "supplier", "supplier_name"),
	"Payment Entry": (None, "party", "party_name"),
}


def _check(doctype, name):
	if doctype not in EMAILABLE:
		frappe.throw(_("{0} cannot be emailed from here").format(doctype))
	frappe.has_permission(doctype, "email", doc=name, throw=True)
	return frappe.get_doc(doctype, name)


def _recipient(doc):
	if doc.get("contact_email"):
		return doc.contact_email
	party_type, party_field, _name = EMAILABLE[doc.doctype]
	party_type = party_type or doc.get("quotation_to") or doc.get("party_type")
	party = doc.get(party_field)
	if not (party_type and party):
		return ""
	from frappe.contacts.doctype.contact.contact import get_default_contact

	contact = get_default_contact(party_type, party)
	email = frappe.db.get_value("Contact", contact, "email_id") if contact else None
	return email or frappe.db.get_value(party_type, party, "email_id") or ""


@frappe.whitelist()
def get_email_draft(doctype, name):
	doc = _check(doctype, name)
	subject, message = f"{doctype}: {name}", ""
	template = frappe.get_meta(doctype).default_email_template
	if template and frappe.db.exists("Email Template", template):
		out = frappe.get_doc("Email Template", template).get_formatted_email(doc.as_dict())
		subject, message = out["subject"], out["message"]
	if doctype == "Sales Invoice" and doc.docstatus == 0 and not doc.is_return:
		# A draft prints as a Proforma Invoice, so the email must not call it a tax invoice.
		subject = subject.replace("Tax Invoice", "Proforma Invoice")
		message = message.replace("tax invoice", "proforma invoice")
	sender = frappe.db.get_value("Email Account", {"default_outgoing": 1, "enable_outgoing": 1}, "email_id")
	return {
		"recipients": _recipient(doc),
		"subject": subject,
		"message": message,
		"sender": sender,
		"print_format": frappe.get_meta(doctype).default_print_format or "Standard",
	}


@frappe.whitelist(methods=["POST"])
def send_document_email(doctype, name, recipients, subject, message, cc=None):
	doc = _check(doctype, name)
	to = _addresses(recipients)
	if not to:
		frappe.throw(_("Enter at least one email address"))
	if not (subject or "").strip():
		frappe.throw(_("Enter a subject"))

	from frappe.core.doctype.communication.email import make

	comm = make(
		doctype=doctype,
		name=doc.name,
		recipients=", ".join(to),
		cc=", ".join(_addresses(cc)) or None,
		subject=subject,
		content=message,
		send_email=True,
		print_format=frappe.get_meta(doctype).default_print_format or "Standard",
		print_letterhead=True,
		attachments=[],
		now=True,
	)
	queue = frappe.db.get_value(
		"Email Queue", {"communication": comm["name"]}, ["status", "error"], as_dict=True
	) or {}
	if queue.get("status") == "Error":
		frappe.throw(_("The email could not be sent: {0}").format((queue.get("error") or "").strip().splitlines()[-1:]))
	return {"status": queue.get("status") or "Queued", "recipients": to}


def _addresses(value):
	out = []
	for part in (value or "").replace(";", ",").split(","):
		part = part.strip()
		if not part:
			continue
		if not validate_email_address(part):
			frappe.throw(_("{0} is not a valid email address").format(part))
		out.append(part)
	return out
