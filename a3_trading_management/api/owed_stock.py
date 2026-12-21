"""Owed stock: batch material a work order started without.

A sheet, channel bar or tube not bought yet has no batch to take from, so a
work order that left Material short of one cannot take it yet. What it lacks is
"owed", and Live Stock and the work order show it as negative stock:

* sheets: the rows recorded as owed on the work order's sheet plan, as pieces,
  cm2 and about how many sheets (sheet_cut.owed_sheets). They are cut
  automatically from the first sheets received, oldest work order first.
* channels, tubes and other length items: what work orders in production still
  need beyond the stock there, oldest work order first. Nothing has to be cut
  ahead: the Manufacture entry at Delivery takes it from the bar received
  (cut_material.apply_best_fit), and the rest of the bar stays as a piece.

Nothing is blocked: a trailer may be delivered while material is owed. Its
Manufacture entry then leaves the owed batch rows out (trim_to_stock), they are
kept on the work order (plan "late" / sheet "pending"), still show as owed,
and are issued to it when bought (sheet_cut.settle / settle_late)."""

import frappe
from frappe.utils import flt

from a3_trading_management.api.sheet_cut import is_sheet_item, owed_sheets, owed_summary


def _length_owed():
	"""{(item_code, warehouse): {"qty", "work_orders": [{name, qty}]}} for batch
	items other than sheets, oldest work order first."""
	rows = frappe.db.sql("""
		select wi.item_code, coalesce(wi.source_warehouse, w.source_warehouse) as wh, w.name,
			sum(wi.required_qty - wi.consumed_qty) as need
		from `tabWork Order Item` wi
		join `tabWork Order` w on w.name = wi.parent
		join `tabItem` i on i.name = wi.item_code
		where w.docstatus < 2 and i.has_batch_no = 1 and i.is_stock_item = 1
			and ifnull(i.custom_cut_type, '') != 'Sheet'
			and w.custom_production_stage in ('Fabrication', 'Assembly', 'Paint', 'QC', 'Delivery')
			and not exists (select 1 from `tabStock Entry` se where se.work_order = w.name
				and se.purpose = 'Manufacture' and se.docstatus = 1)
		group by wi.item_code, wh, w.name
		having need > 0
		order by w.creation asc""", as_dict=True)
	out, left = {}, {}
	for r in rows:
		key = (r.item_code, r.wh)
		if key not in left:
			left[key] = max(0.0, flt(frappe.db.get_value("Bin", {"item_code": r.item_code, "warehouse": r.wh},
			                                             "actual_qty")))
		short = flt(r.need) - left[key]
		left[key] = max(0.0, left[key] - flt(r.need))
		if short > 1e-6:
			o = out.setdefault(key, {"qty": 0.0, "work_orders": []})
			o["qty"] += short
			o["work_orders"].append({"name": r.name, "qty": flt(short, 3)})
	return out


def trim_to_stock(se):
	"""Manufacture entry: batch rows are cut down to the stock there. A sheet row
	with no piece (owed sheet) is dropped; the sheet plan keeps it owed. Returns
	[[item_code, qty, warehouse]] owed of the other batch items."""
	from a3_trading_management.api.cut_material import pieces

	taken, rows, late = {}, [], []
	for d in se.items:
		if not d.s_warehouse or not frappe.get_cached_value("Item", d.item_code, "has_batch_no") \
				or frappe.get_cached_value("Item", d.item_code, "has_serial_no"):
			rows.append(d)
			continue
		if is_sheet_item(d.item_code):
			if d.get("batch_no"):
				rows.append(d)
			continue
		cf = flt(d.conversion_factor) or 1
		need = flt(d.get("transfer_qty")) or flt(d.qty) * cf
		key = (d.item_code, d.s_warehouse)
		if key not in taken:
			taken[key] = sum(flt(p.qty) for p in pieces(d.item_code, d.s_warehouse))
		take = min(need, max(0.0, taken[key]))
		taken[key] -= take
		if take > 1e-6:
			d.qty = take / cf
			d.transfer_qty = take
			rows.append(d)
		if need - take > 1e-6:
			late.append([d.item_code, flt(need - take, 4), d.s_warehouse])
	se.set("items", [])
	for i, d in enumerate(rows, 1):
		d.idx = i
		se.append("items", d)
	return late


def _late_owed():
	"""Owed by trailers already delivered: plan "late" rows."""
	out = {}
	for w in frappe.get_all("Work Order", filters={"custom_sheet_plan": ["like", '%"late": [[%'], "docstatus": 1},
	                        fields=["name", "custom_sheet_plan"], order_by="creation asc"):
		from a3_trading_management.api.sheet_cut import plan_doc

		for it, qty, wh in plan_doc(w.custom_sheet_plan)["late"]:
			o = out.setdefault((it, wh), {"qty": 0.0, "work_orders": []})
			o["qty"] += flt(qty)
			o["work_orders"].append({"name": w.name, "qty": flt(qty, 3)})
	return out


def owed_stock():
	"""Everything owed, per item and warehouse: {(item_code, warehouse): {qty,
	uom, sheets (sheets only), is_sheet, work_orders, text}}. `qty` is in the
	stock unit (cm2 for a sheet)."""
	out = {}
	for key, o in owed_sheets().items():
		out[key] = {"qty": o["area"], "sheets": o["sheets"], "is_sheet": True,
		            "work_orders": [w["name"] for w in o["work_orders"]]}
	for src in (_late_owed(), _length_owed()):
		for key, o in src.items():
			if out.get(key, {}).get("is_sheet"):
				continue
			cur = out.setdefault(key, {"qty": 0.0, "sheets": None, "is_sheet": False, "work_orders": []})
			cur["qty"] += o["qty"]
			cur["work_orders"] += [w["name"] for w in o["work_orders"] if w["name"] not in cur["work_orders"]]
	for (item_code, _wh), o in out.items():
		o["uom"] = frappe.get_cached_value("Item", item_code, "stock_uom") or ""
		o["item_name"] = frappe.get_cached_value("Item", item_code, "item_name") or item_code
		o["text"] = owed_text(o)
	return out


def owed_text(o):
	head = ("−{0} sheet{1}".format(o["sheets"], "" if o["sheets"] == 1 else "s") if o.get("is_sheet")
	        else "−{0:g} {1}".format(flt(o["qty"], 3), o.get("uom") or ""))
	return "{0} owed".format(head)


def owed_for_work_order(wo):
	"""One work order's owed material, for its detail screen."""
	out = [{**r, "kind": "sheet", "uom": frappe.get_cached_value("Item", r["item_code"], "stock_uom")}
	       for r in owed_summary(wo)]
	for (item_code, wh), o in list(_length_owed().items()) + list(_late_owed().items()):
		if is_sheet_item(item_code):
			continue
		mine = next((w for w in o["work_orders"] if w["name"] == wo.name), None)
		if mine:
			out.append({"kind": "length", "item_code": item_code,
			            "item_name": frappe.get_cached_value("Item", item_code, "item_name") or item_code,
			            "qty": mine["qty"], "uom": frappe.get_cached_value("Item", item_code, "stock_uom"),
			            "warehouse": wh})
	return out
