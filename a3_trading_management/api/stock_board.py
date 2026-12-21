# Implements: Live Stock — total quantity existing for each item together with the
# warehouse and location holding it, trailers as identified units (task 29).
"""Additions to the stock board for A3 Trading (EXTRA POINT 4).

The existing board shows one row per item and warehouse. Two things the trading
business needs on top:

* the TOTAL quantity existing for each item, with every warehouse holding it named
  alongside — so a buyer can see "40 in all, across three stores" without adding up
  the rows themselves;
* serialised trailers listed as the identified units they are. A trailer is not a
  quantity: it has a chassis number, and stock of trailers is a list of those.
"""

import frappe
from frappe import _
from frappe.utils import flt


def _num(v):
	"""16640000 -> 16,640,000; 2.5 -> 2.5 (never 1.664e+07)."""
	return "{:,.3f}".format(flt(v)).rstrip("0").rstrip(".")


@frappe.whitelist()
def item_totals(limit=500):
	"""Total quantity per item, with the warehouses and locations holding it."""
	frappe.has_permission("Bin", "read", throw=True)
	bins = frappe.get_all(
		"Bin",
		fields=["item_code", "warehouse", "actual_qty", "stock_uom"],
		filters={"actual_qty": ["!=", 0]},
		limit_page_length=0,
	)
	names = {b.item_code for b in bins}
	item_names = dict(frappe.get_all(
		"Item", filters={"name": ["in", list(names)]}, fields=["name", "item_name"], as_list=True
	)) if names else {}

	out = {}
	for b in bins:
		row = out.setdefault(b.item_code, {
			"item_code": b.item_code,
			"item_name": item_names.get(b.item_code) or b.item_code,
			"uom": b.stock_uom or "",
			"total_qty": 0.0,
			"locations": [],
		})
		row["total_qty"] += flt(b.actual_qty)
		row["locations"].append({"warehouse": b.warehouse, "qty": flt(b.actual_qty)})

	# Owed batch material (work orders started without it) shows as negative.
	from a3_trading_management.api.owed_stock import owed_stock

	for (item_code, wh), o in owed_stock().items():
		row = out.setdefault(item_code, {"item_code": item_code, "item_name": o["item_name"], "uom": o["uom"],
		                                 "total_qty": 0.0, "locations": []})
		row.setdefault("owed", []).append(o["text"])
		row["owed_qty"] = flt(row.get("owed_qty")) + flt(o["qty"])
		# Shown as negative stock: what is there less what is owed.
		row["total_qty"] -= flt(o["qty"])

	# Owed items first (they need buying), then the largest holdings.
	rows = sorted(out.values(), key=lambda r: (not r.get("owed"), -r["total_qty"]))
	for r in rows:
		r["locations"].sort(key=lambda l: -l["qty"])
		r["warehouse_count"] = len(r["locations"])
		# A short "where it is" line for the board, longest holding first.
		r["owed"] = "; ".join(r.get("owed") or [])
		r["where"] = ", ".join(
			f"{l['warehouse']} ({_num(l['qty'])})" for l in r["locations"][:3]
		) + (f" +{len(r['locations']) - 3} more" if len(r["locations"]) > 3 else "")
	return rows[: int(limit or 500)]


@frappe.whitelist()
def trailer_units():
	"""Trailers standing in a warehouse, as identified units.

	* numbered trailers (Trailer Serial) in a warehouse that are In Stock, or Sold
	  to a sales order but not dispatched yet (they are still in the yard);
	* trailer stock with no chassis record (bought or opening stock): one row per
	  trailer type and warehouse with its quantity, so the tab adds up to the
	  stock figures.
	Grouped by warehouse so the board can show where each chassis is standing."""
	if not frappe.db.exists("DocType", "Trailer Serial"):
		return []
	frappe.has_permission("Trailer Serial", "read", throw=True)
	rows = frappe.get_all(
		"Trailer Serial",
		filters={"status": ["in", ["In Stock", "Sold"]], "warehouse": ["is", "set"]},
		fields=["name", "serial_no", "chassis_number", "trailer_type", "warehouse", "status", "sales_order",
		        "production_stage", "chassis_embossed"],
		order_by="warehouse asc, creation asc",
	)
	numbered = {}
	for r in rows:
		r.qty = 1
		numbered[(r.trailer_type, r.warehouse)] = numbered.get((r.trailer_type, r.warehouse), 0) + 1
	trailer_items = set(frappe.get_all("Trailer Serial", distinct=True, pluck="trailer_type")) | set(
		frappe.get_all("Item", filters={"item_group": "TRAILER"}, pluck="name"))
	if trailer_items:
		for b in frappe.get_all("Bin", filters={"item_code": ["in", list(trailer_items)], "actual_qty": [">", 0]},
		                        fields=["item_code", "warehouse", "actual_qty"]):
			extra = int(flt(b.actual_qty)) - numbered.get((b.item_code, b.warehouse), 0)
			if extra > 0:
				rows.append(frappe._dict(name=None, serial_no=None, chassis_number=None, trailer_type=b.item_code,
				                         warehouse=b.warehouse, status="No chassis record", sales_order=None,
				                         production_stage=None, qty=extra))
	for r in rows:
		r.item_name = frappe.get_cached_value("Item", r.trailer_type, "item_name") or r.trailer_type
	grouped = {}
	for r in rows:
		grouped.setdefault(r.warehouse or _("Unassigned"), []).append(r)
	return [
		{"warehouse": wh, "count": sum(u.qty for u in units), "units": units}
		for wh, units in sorted(grouped.items())
	]


@frappe.whitelist()
def stock_additions():
	"""Both additions in one call, for the Live Stock page controller."""
	totals = item_totals()
	trailers = trailer_units()
	return {
		"item_totals": totals,
		"trailer_groups": trailers,
		"trailer_count": sum(g["count"] for g in trailers),
		"distinct_items": len(totals),
	}
