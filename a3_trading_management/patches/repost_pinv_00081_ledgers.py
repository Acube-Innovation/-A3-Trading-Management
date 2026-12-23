"""23 Dec 2026: on 25 Nov the live ACC-PINV-2026-00081 (3 x STO-ITEM-2026-00095 from
Redlines) lost its GL and Stock Ledger rows to a manual delete in Desk, leaving it
submitted with no stock and no payable. Re-post them from the invoice itself.
Does nothing where the invoice is missing, not a submitted stock invoice, or already
has ledger rows, so it is safe on any site and on a re-run."""

import frappe

NAME = "ACC-PINV-2026-00081"


def execute():
	if not frappe.db.exists("Purchase Invoice", {"name": NAME, "docstatus": 1, "update_stock": 1}):
		return
	if frappe.db.exists("GL Entry", {"voucher_no": NAME}) or frappe.db.exists("Stock Ledger Entry", {"voucher_no": NAME}):
		return
	doc = frappe.get_doc("Purchase Invoice", NAME)
	frappe.db.delete("Payment Ledger Entry", {"voucher_type": "Purchase Invoice", "voucher_no": NAME})  # make_gl_entries recreates it
	doc.update_stock_ledger()
	doc.make_gl_entries()
