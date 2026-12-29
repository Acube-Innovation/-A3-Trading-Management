"""Bill and item warnings warn without stopping; a work order moves back one stage.

    bench --site <site> execute a3_trading_management.tests.check_warnings_and_move_back.run \\
        --kwargs "{'packed': 'STO-ITEM-...', 'work_order': 'MFG-WO-...'}"

`packed`: a stock item named like "BOX (100 PCS)", bought before, with a Box unit.
`work_order`: a draft one at Material (best with sheets in stock). Saves nothing.
"""

import json
from unittest.mock import patch

import frappe

from a3_trading_management.api import avg_rate, bill_check, buying, manufacturing
from a3_trading_management.api.sheet_cut import plan_doc


def _refused(fn, *args):
	try:
		fn(*args)
	except frappe.ValidationError:
		return True
	return False


def run(packed, work_order):
	for name, size in {"PAINT DRUM 18 LTR": "18 LTR", "PAPER BOX (100 PCS)": "100 PCS", "LPG CYL-22KG": "22KG",
	                   "AIR TANK 35 LTR": None, "MS CHANNEL 150 x 14.7 kg x 12M": None, "TOOL BOX LOCK": None}.items():
		assert bill_check.pack_size(name) == size, name
	try:
		with patch.object(frappe.db, "commit"):
			_warnings(packed)
			_move_back(work_order)
	finally:
		frappe.db.rollback()
	print("OK")


def _warnings(packed):
	stock_uom, factors = frappe.get_cached_value("Item", packed, "stock_uom"), buying._item_uoms(packed)[1]
	box, holds = next((u, f) for u, f in factors.items() if f > 1)
	usual = avg_rate.average_rate(packed)

	def check(uom, rate):
		return bill_check.check_bill(items=json.dumps([{"item_code": packed, "uom": uom, "rate": rate}]))

	assert check(box, usual * holds) == []
	assert len(check(box, usual * holds * 3)) == 1
	assert len(check(box, usual * holds / 3)) == 1
	assert len(check(stock_uom, usual * holds)) == 2, "a box price on a single piece: rate and pack"

	# Wrong bill: saved all the same, with the message, and warned again on approval.
	frappe.clear_messages()
	supplier = frappe.db.get_value("Supplier", {"disabled": 0}, "name")
	bill = buying.create_purchase_invoice(supplier, json.dumps([
		{"item_code": packed, "uom": stock_uom, "qty": 1, "rate": usual * holds}]), bill_no="TEST-WARN", bill_date=frappe.utils.today())
	assert any("usually about" in str(m) for m in frappe.message_log)
	assert len(bill_check.check_bill(name=bill["name"])) == 2

	made = manufacturing.create_item("ZZ TEST THINNER DRUM 18 LTR", stock_uom="Nos")
	assert "18 LTR" in made["warning"]
	doc = frappe.get_doc("Item", made["name"])
	doc.append("uoms", {"uom": box, "conversion_factor": 18})
	assert bill_check.item_warning(doc) == []

	# Even a broken check must not stop a bill or an item.
	with patch.object(bill_check, "average_rates", side_effect=Exception("broken")), \
	     patch.object(bill_check, "pack_size", side_effect=Exception("broken")):
		bill = buying.create_purchase_invoice(supplier, json.dumps([
			{"item_code": packed, "uom": stock_uom, "qty": 1, "rate": usual}]), bill_no="TEST-WARN-2", bill_date=frappe.utils.today())
		assert bill["name"] and manufacturing.create_item("ZZ TEST OIL DRUM 18 LTR", stock_uom="Nos")["name"]


def _move_back(name):
	back, plan = manufacturing.move_back_stage, lambda: plan_doc(frappe.db.get_value("Work Order", name, "custom_sheet_plan"))
	assert _refused(back, name, "x", "Material"), "nothing before Material"
	manufacturing.advance_stage(name, allow_shortage=1)
	before, batches = plan(), frappe.db.count("Batch")
	assert _refused(back, name, " ", "Fabrication"), "a reason is needed"
	out = back(name, "pressed by mistake", "Fabrication")
	assert (out["stage"], out["stage_history"][-1]["notes"]) == ("Material", "Moved back: pressed by mistake")
	assert _refused(back, name, "x", "Fabrication"), "a second click must not go back again"
	manufacturing.advance_stage(name, allow_shortage=1)
	assert (plan(), frappe.db.count("Batch")) == (before, batches), "sheets must not be cut twice"
	manufacturing.advance_stage(name)
	assert back(name, "rework", "Assembly")["stage"] == "Fabrication"
	stages = set(frappe.get_all("Trailer Serial", filters={"work_order": name}, pluck="production_stage"))
	assert stages <= {"Fabrication"}, stages
	posted = frappe.db.get_value("Work Order", {"docstatus": 1, "custom_production_stage": "Delivery"}, "name")
	assert not posted or _refused(back, posted, "x", "Delivery")
	print("cut", len(before["cut"]), "owed", len(before["pending"]), "serials", stages, "posted tried", posted)
