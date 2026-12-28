"""A second draft Sales Invoice for the same order or delivery line is refused.

    bench --site <site> execute a3_trading_management.tests.check_duplicate_invoice.run \\
        --kwargs "{'sales_order': 'SAL-ORD-...', 'delivery_notes': ['DN-1', 'DN-2']}"

Needs an unbilled order, and two unbilled notes of one other order. Saves nothing.
"""

from unittest.mock import patch

import frappe

from a3_trading_management.api import selling


def _refused(fn, *args):
	try:
		fn(*args)
	except frappe.ValidationError as e:
		assert "already bills" in str(e), e
		return
	raise AssertionError(f"{fn.__name__}{args} made a duplicate draft")


def run(sales_order, delivery_notes):
	first, second = delivery_notes
	parent_order = frappe.db.get_value("Delivery Note Item", {"parent": first}, "against_sales_order")
	try:
		with patch.object(frappe.db, "commit"):
			selling.make_invoice_from_so(sales_order)
			_refused(selling.make_invoice_from_so, sales_order)
			si = selling.invoice_delivery(first)["name"]
			_refused(selling.invoice_delivery, first)
			_refused(selling.make_invoice_from_so, parent_order)
			selling.invoice_delivery(second)  # another note of the same order is fine
			frappe.get_doc("Sales Invoice", si).save()  # editing the draft is fine
			frappe.db.delete("Sales Invoice", {"name": si})  # not delete_doc: that needs Redis running
			selling.invoice_delivery(first)  # and once the draft is gone, so is the block
	finally:
		frappe.db.rollback()
	print("OK")
