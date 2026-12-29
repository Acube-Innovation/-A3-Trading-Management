"""10.5 sheets on a BOM (10 Nos + 1 half row in cm2) reach the cutting as those pieces.

    bench --site <site> execute a3_trading_management.tests.check_full_sheets.run \\
        --kwargs "{'item': 'STO-ITEM-...', 'sheet': 'STO-ITEM-...'}"

`item` is what the BOM builds, `sheet` a sheet item with a size. Saves nothing.
"""

from unittest.mock import patch

import frappe
from frappe.utils import flt

from a3_trading_management.api import manufacturing, sheet_cut


def run(item, sheet):
	length, width = sheet_cut.sheet_size(sheet)
	half = flt(length / 2, 3)
	want = [(length, width, 10), (half, width, 1)]
	rows = [{"item_code": sheet, "qty": 1, "cut_shape": "Rectangle", "cut_dims": {"length": l, "width": w},
	         "cut_pieces": n} for l, w, n in want]
	try:
		with patch.object(frappe.db, "commit"):
			draft = frappe.get_doc("BOM", manufacturing.save_bom(item, rows)["name"])
			assert all(r.amount > 0 for r in draft.items), "a draft must cost its Nos row too (is the sheet priced?)"
			bom = frappe.get_doc("BOM", manufacturing.save_bom(item, rows, submit=1, set_default=0)["name"])
			assert [(r.custom_cut_length_cm, r.custom_cut_width_cm, r.custom_cut_pieces) for r in bom.items] == want
			assert [(r.qty, r.uom) for r in bom.items] == [(10, "Nos"), (flt(half * width, 4), bom.items[1].stock_uom)], [(r.qty, r.uom) for r in bom.items]
			area = sum(l * w * n for l, w, n in want)
			assert abs(sum(r.stock_qty for r in bom.items) - area) < 0.1

			wo = frappe.new_doc("Work Order")
			wo.update({"production_item": item, "bom_no": bom.name, "qty": 1, "company": bom.company})
			wo.set_required_items()
			assert abs(sum(r.required_qty for r in wo.required_items) - area) < 0.1
			assert [(r.length, r.width, r.pieces) for r in sheet_cut.needs(wo)] == want

			# The work order popup saves one row per size.
			wo.set("required_items", [])
			for l, w, n in want:
				wo.append("required_items", {"item_code": sheet, "required_qty": l * w * n, "custom_cut_shape": "Rectangle",
				                             "custom_cut_length_cm": l, "custom_cut_width_cm": w, "custom_cut_pieces": n})
			assert [(r.length, r.width, r.pieces) for r in sheet_cut.needs(wo)] == want
	finally:
		frappe.db.rollback()
	print("OK")
