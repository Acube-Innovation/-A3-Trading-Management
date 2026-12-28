"""Quotation: Supervisor approves, Super Admin submits, a draft Sales Order follows.
Also the completed / pending trailer count of the Sales Orders page.

    bench --site <site> execute a3_trading_management.tests.check_quotation_approval.run

Needs one customer without payment terms and one sales item. Saves nothing.
"""

from unittest.mock import patch

import frappe

from a3_trading_management.api import selling, supervisor_portal


def _refused(text, fn, *args):
	try:
		fn(*args)
	except frappe.ValidationError as e:
		assert text in str(e), e
		return
	raise AssertionError(f"{fn.__name__}{args} was allowed")


def run():
	assert selling.trailer_progress(2, 0, ["Sold"]) == (1, 1)
	assert selling.trailer_progress(7, 7, []) == (7, 0)  # opening stock, no serials
	assert selling.trailer_progress(75, 14, ["Delivered"] * 14) == (14, 61)
	assert selling.trailer_progress(3, 1, ["Sold"]) == (2, 1)  # one from opening stock, one built

	customer = frappe.db.get_value("Customer", {"disabled": 0, "payment_terms": ["is", "not set"]})
	item = frappe.db.get_value("Item", {"disabled": 0, "is_sales_item": 1, "has_variants": 0})
	approved_by = lambda: frappe.db.get_value("Quotation", name, "custom_supervisor_approved_by")
	try:
		with patch.object(frappe.db, "commit"):
			name = selling.create_quotation(customer, [{"item_code": item, "qty": 2, "rate": 100}])["name"]
			_refused("Supervisor approves", selling.submit_quotation, name)

			doc = frappe.get_doc("Quotation", name)
			doc.custom_supervisor_approved_by = "Administrator"
			doc.save()
			assert not approved_by(), "the approval was typed in"

			supervisor_portal.approve_quotation(name)
			doc = frappe.get_doc("Quotation", name)
			selling.price_quotation(name, {doc.items[0].name: 120})
			assert approved_by(), "pricing dropped the approval"
			doc.reload()
			doc.items[0].qty = 3
			doc.save()
			assert not approved_by(), "a changed quantity kept the approval"

			supervisor_portal.approve_quotation(name)
			selling.submit_quotation(name)
			orders = frappe.get_all("Sales Order Item", filters={"prevdoc_docname": name}, fields=["parent", "docstatus", "qty", "rate"])
			assert [(o.docstatus, o.qty, o.rate) for o in orders] == [(0, 3, 120)], orders
			_refused("already on draft", selling.make_sales_order_from_quotation, name)
			assert next(q for q in selling.list_quotations() if q.name == name)["draft_order"] == orders[0].parent
	finally:
		frappe.db.rollback()
	print("OK")
