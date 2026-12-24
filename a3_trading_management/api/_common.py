# Implements: shared read/action helpers behind the Phase 3 and 4 portal screens.
"""Common ground for the trading portal screens.

Every screen in Phases 3 and 4 is a view onto a document ERPNext already posts —
Purchase Order, Purchase Receipt, Payment Entry, Journal Entry, Sales Order,
Delivery Note, Sales Invoice. Nothing here keeps its own ledger or its own copy of
a balance: the scope is explicit that no parallel books are built, so each screen
reads the real document and each action calls the real submit.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt


def rows(doctype, fields, filters=None, search=None, search_fields=None,
         limit=200, order_by="modified desc"):
	"""A permission-checked list read, with an optional `like` across `search_fields`."""
	frappe.has_permission(doctype, "read", throw=True)
	or_filters = None
	if search and search_fields:
		like = f"%{search}%"
		or_filters = {f: ["like", like] for f in search_fields}
	return frappe.get_all(
		doctype,
		fields=fields,
		filters=filters or {},
		or_filters=or_filters,
		limit_page_length=cint(limit) or 200,
		order_by=order_by,
	)


def status_counts(doctype, field="status", filters=None):
	out = {}
	for r in frappe.get_all(
		doctype, fields=[field, "count(name) as n"], filters=filters or {}, group_by=field
	):
		out[r.get(field) or "—"] = r.n
	return out


def submit_document(doctype, name):
	"""Submit a draft through the document's own controller.

	Deliberately `doc.submit()` rather than a status write: submitting a Purchase
	Invoice is what posts it to the ledger, and short-cutting that would be exactly
	the parallel book the scope rules out.
	"""
	frappe.has_permission(doctype, "submit", throw=True)
	doc = frappe.get_doc(doctype, name)
	if doc.docstatus != 0:
		frappe.throw(_("{0} {1} is not a draft").format(_(doctype), name))
	doc.submit()
	frappe.db.commit()
	return {"name": doc.name, "docstatus": doc.docstatus, "status": doc.get("status")}


def cancel_document(doctype, name):
	frappe.has_permission(doctype, "cancel", throw=True)
	doc = frappe.get_doc(doctype, name)
	doc.cancel()
	frappe.db.commit()
	return {"name": doc.name, "docstatus": doc.docstatus, "status": doc.get("status")}


def apply_taxes(doc):
	"""VAT on a buying or selling document the portal creates.

	ERPNext only fills the taxes table from `taxes_and_charges` in the Desk form;
	a document built in code gets none, so every portal order and invoice went
	out without VAT. Choose the template the way the Desk form would — a Tax
	Rule matching the party, else the company's default template — and add its
	rows. A document that already carries taxes (mapped from an order that had
	them) is left alone."""
	field = doc.meta.get_field("taxes_and_charges")
	if not field or doc.get("taxes"):
		return
	master = field.options
	template = doc.get("taxes_and_charges")
	if not template:
		party_type = "Supplier" if master.startswith("Purchase") else "Customer"
		party = doc.get(party_type.lower())
		if party:
			from erpnext.accounts.party import set_taxes

			try:
				template = set_taxes(
					party, party_type, doc.get("posting_date") or doc.get("transaction_date"), doc.company,
					customer_group=frappe.db.get_value("Customer", party, "customer_group") if party_type == "Customer" else None,
					supplier_group=frappe.db.get_value("Supplier", party, "supplier_group") if party_type == "Supplier" else None,
					tax_category=doc.get("tax_category"),
				)
			except Exception:
				template = None  # no rule applies; fall through to the default
	if not template:
		template = frappe.db.get_value(master, {"company": doc.company, "is_default": 1, "disabled": 0})
	if not template:
		return
	from erpnext.controllers.accounts_controller import get_taxes_and_charges

	doc.taxes_and_charges = template
	doc.set("taxes", [])
	for row in get_taxes_and_charges(master, template) or []:
		doc.append("taxes", row)
	doc.calculate_taxes_and_totals()


def set_payment_reference(pe, against, reference_no=None, reference_date=None):
	"""Payment Entry refuses a bank-side payment without a reference number and date.
	Use the ones given, else the invoice it settles and today, so drafting a payment
	works whichever default account (cash or bank) the company has."""
	if reference_no:
		pe.reference_no = reference_no
	if reference_date:
		pe.reference_date = reference_date
	account = pe.paid_from if pe.payment_type == "Pay" else pe.paid_to
	if account and frappe.db.get_value("Account", account, "account_type") == "Bank":
		pe.reference_no = pe.reference_no or against
		pe.reference_date = pe.reference_date or pe.posting_date or frappe.utils.nowdate()


def default_company():
	return (
		frappe.defaults.get_user_default("Company")
		or frappe.db.get_single_value("Global Defaults", "default_company")
		or (frappe.get_all("Company", pluck="name", limit=1) or [None])[0]
	)


def money(value, currency=None):
	return frappe.utils.fmt_money(flt(value), currency=currency or _currency())


def _currency():
	company = default_company()
	return company and frappe.db.get_value("Company", company, "default_currency") or ""


def ageing_bucket(days):
	"""Standard ageing buckets, used by the supplier and receivable screens."""
	days = cint(days)
	if days <= 0:
		return "Not due"
	if days <= 30:
		return "1-30"
	if days <= 60:
		return "31-60"
	if days <= 90:
		return "61-90"
	return "90+"


# ---------------------------------------------------------------------------
# Pop-ups: the document viewer and the pickers the line editors use
# ---------------------------------------------------------------------------

# What the portal's document viewer may show, and which fields it reads. Anything
# not listed here cannot be opened through it.
VIEWABLE = {
	"Material Request": {"party": None, "lines": "items",
		"line_fields": ["item_code", "item_name", "qty", "uom", "warehouse", "schedule_date", "ordered_qty", "received_qty"],
		"head": ["transaction_date", "schedule_date", "material_request_type"]},
	"Purchase Order": {"party": "supplier", "party_name": "supplier_name", "lines": "items",
		"line_fields": ["item_code", "item_name", "qty", "uom", "rate", "amount", "warehouse", "received_qty", "billed_amt", "schedule_date"],
		"head": ["transaction_date", "schedule_date", "net_total", "taxes_and_charges", "total_taxes_and_charges", "grand_total", "per_received", "per_billed"]},
	"Purchase Receipt": {"party": "supplier", "party_name": "supplier_name", "lines": "items",
		"line_fields": ["item_code", "item_name", "received_qty", "rejected_qty", "qty", "uom", "rate", "amount", "warehouse", "purchase_order"],
		"head": ["posting_date", "net_total", "taxes_and_charges", "total_taxes_and_charges", "grand_total", "per_billed"]},
	"Purchase Invoice": {"party": "supplier", "party_name": "supplier_name", "lines": "items",
		"line_fields": ["item_code", "item_name", "qty", "uom", "rate", "amount", "purchase_receipt"],
		"head": ["posting_date", "due_date", "net_total", "taxes_and_charges", "total_taxes_and_charges", "grand_total", "outstanding_amount", "custom_approval_hold", "custom_hold_reason"]},
	"Sales Order": {"party": "customer", "party_name": "customer_name", "lines": "items",
		"line_fields": ["item_code", "item_name", "qty", "uom", "rate", "amount", "warehouse", "delivered_qty", "billed_amt", "delivery_date"],
		"head": ["transaction_date", "delivery_date", "net_total", "taxes_and_charges", "total_taxes_and_charges", "grand_total", "per_delivered", "per_billed"]},
	"Delivery Note": {"party": "customer", "party_name": "customer_name", "lines": "items",
		"line_fields": ["item_code", "item_name", "qty", "uom", "rate", "amount", "warehouse", "against_sales_order"],
		"head": ["posting_date", "net_total", "taxes_and_charges", "total_taxes_and_charges", "grand_total", "custom_trailer_serial", "custom_chassis_number", "remarks", "per_billed"]},
	"Sales Invoice": {"party": "customer", "party_name": "customer_name", "lines": "items",
		"line_fields": ["item_code", "item_name", "qty", "uom", "rate", "amount", "delivery_note"],
		"head": ["posting_date", "due_date", "net_total", "taxes_and_charges", "total_taxes_and_charges", "grand_total", "outstanding_amount", "custom_trailer_serial", "custom_chassis_number"]},
	"Payment Entry": {"party": "party", "party_name": "party_name", "lines": "references",
		"line_fields": ["reference_doctype", "reference_name", "total_amount", "outstanding_amount", "allocated_amount"],
		"head": ["posting_date", "payment_type", "party_type", "mode_of_payment", "paid_from", "paid_to", "paid_amount", "received_amount", "reference_no"]},
	"Quotation": {"party": "party_name", "party_name": "customer_name", "lines": "items",
		"line_fields": ["item_code", "item_name", "qty", "uom", "rate", "amount"],
		"head": ["transaction_date", "valid_till", "net_total", "taxes_and_charges", "total_taxes_and_charges", "grand_total"]},
	"Journal Entry": {"party": None, "lines": "accounts",
		"line_fields": ["account", "party_type", "party", "debit_in_account_currency", "credit_in_account_currency", "user_remark"],
		"head": ["posting_date", "voucher_type", "total_debit", "total_credit", "user_remark"]},
}


@frappe.whitelist()
def get_document(doctype, name):
	"""One document, read for the portal's viewer pop-up: its header fields, its
	lines, and whether it is still a draft."""
	if doctype not in VIEWABLE:
		frappe.throw(_("{0} cannot be shown here").format(doctype))
	frappe.has_permission(doctype, "read", doc=name, throw=True)
	doc = frappe.get_doc(doctype, name)
	# Blank the fields above the reader's permission level (the Supervisor's
	# hidden prices), as Desk's form would.
	doc.apply_fieldlevel_read_permissions()
	spec = VIEWABLE[doctype]
	head = {f: doc.get(f) for f in spec["head"] if doc.meta.has_field(f)}
	lines = []
	for r in doc.get(spec["lines"]) or []:
		row = {f: r.get(f) for f in spec["line_fields"] if r.meta.has_field(f)}
		row["name"] = r.name
		lines.append(row)
	return {
		"doctype": doctype, "name": doc.name, "docstatus": doc.docstatus,
		"status": doc.get("status") or ("Draft" if doc.docstatus == 0 else "Submitted" if doc.docstatus == 1 else "Cancelled"),
		"party": doc.get(spec["party"]) if spec["party"] else None,
		"party_name": doc.get(spec.get("party_name")) if spec.get("party_name") else None,
		"currency": doc.get("currency") or _currency(),
		"head": head, "lines": lines, "editable": doc.docstatus == 0,
		"can_email": doc.docstatus < 2 and bool(frappe.has_permission(doctype, "email", doc=doc)),
		"print_remarks": doc.get("custom_print_remarks") or "",
		"can_remark": doc.docstatus == 0 and doc.meta.has_field("custom_print_remarks")
		              and bool(frappe.has_permission(doctype, "write", doc=doc)),
	}


@frappe.whitelist()
def set_print_remarks(doctype, name, remarks=None):
	"""The remark the print preview adds to a document's print; drafts only."""
	if doctype not in VIEWABLE:
		frappe.throw(_("{0} cannot be changed here").format(doctype))
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("write")
	if doc.docstatus != 0:
		frappe.throw(_("{0} is submitted; remarks can only be added to a draft").format(name))
	doc.db_set("custom_print_remarks", (remarks or "").strip() or None)
	return doc.custom_print_remarks


@frappe.whitelist()
def search_items(search=None, price_list=None, limit=300, purchase=0, stock=0):
	"""Items for a line editor (the whole list while nothing is typed), with the price
	from `price_list` when given. Any group, services included, by the same rule as
	the Desk: items that can be sold, bought (`purchase`) or, for stock entries, held
	in stock (`stock`). ERPNext refuses any other item on save."""
	frappe.has_permission("Item", "read", throw=True)
	like = "%{0}%".format((search or "").strip())
	filters = {"disabled": 0, "has_variants": 0}
	filters["is_purchase_item" if cint(purchase) else "is_stock_item" if cint(stock) else "is_sales_item"] = 1
	items = frappe.get_all(
		"Item", filters=filters,
		or_filters={"name": ["like", like], "item_name": ["like", like]},
		fields=["name", "item_name", "stock_uom", "custom_is_trailer"], order_by="item_name", limit_page_length=min(cint(limit) or 300, 500),
	)
	if price_list and items:
		prices = {p.item_code: p.price_list_rate for p in frappe.get_all(
			"Item Price", filters={"price_list": price_list, "item_code": ["in", [i.name for i in items]]},
			fields=["item_code", "price_list_rate"])}
		for i in items:
			i["rate"] = prices.get(i.name, 0)
	return items


@frappe.whitelist()
def search_accounts(search=None, limit=15):
	"""Ledger accounts a journal line may post to."""
	frappe.has_permission("Account", "read", throw=True)
	like = "%{0}%".format((search or "").strip())
	filters = {"is_group": 0, "disabled": 0}
	company = default_company()
	if company:
		filters["company"] = company
	return frappe.get_all("Account", filters=filters, or_filters={"name": ["like", like], "account_name": ["like", like]},
	                      fields=["name", "account_name", "root_type"], order_by="name", limit_page_length=cint(limit) or 15)


@frappe.whitelist()
def search_party(doctype, search=None, limit=100):
	"""Customers or suppliers for a header picker (the whole list while nothing is typed)."""
	if doctype not in ("Customer", "Supplier"):
		frappe.throw(_("Not a party"))
	frappe.has_permission(doctype, "read", throw=True)
	label = "customer_name" if doctype == "Customer" else "supplier_name"
	like = "%{0}%".format((search or "").strip())
	return frappe.get_all(doctype, filters={"disabled": 0}, or_filters={"name": ["like", like], label: ["like", like]},
	                      fields=["name", f"{label} as label"], order_by=label, limit_page_length=min(cint(limit) or 100, 200))


@frappe.whitelist()
def list_warehouses():
	frappe.has_permission("Warehouse", "read", throw=True)
	filters = {"is_group": 0, "disabled": 0}
	company = default_company()
	if company:
		filters["company"] = company
	return frappe.get_all("Warehouse", filters=filters, fields=["name", "warehouse_name"], order_by="warehouse_name")


@frappe.whitelist()
def price_list(kind="buying"):
	field = "buying_price_list" if kind == "buying" else "selling_price_list"
	settings = "Buying Settings" if kind == "buying" else "Selling Settings"
	return (frappe.db.get_single_value(settings, field)
	        or frappe.db.get_value("Price List", {kind: 1, "enabled": 1}, "name"))
