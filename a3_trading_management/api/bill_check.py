"""Warnings on a purchase bill or an item. They never stop anything.

- Rate: the line's rate per stock unit is twice the item's usual rate or more, or
  half or less. Usual = the average over posted bills (avg_rate).
- Pack: the name says a pack ("DRUM 18 LTR", "BOX (100 PCS)") but it counts as 1.
"""

import json
import re
from functools import wraps

import frappe
from frappe import _
from frappe.utils import flt

from a3_trading_management.api.avg_rate import average_rates

TIMES = 2
# Both are needed: "AIR TANK 35 LTR" and "CHANNEL 14.7 kg" are one piece, not packs.
CONTAINER = re.compile(r"\b(BOX|DRUM|CYL|CYLINDER|CAN|PAIL|BUCKET|TIN|BAG|PKT|PACKET|PACK|CARTON)\b", re.I)
SIZE = re.compile(r"(?<![\w.])\d+(?:\.\d+)?\s*(?:LTRS?|LITRES?|LITERS?|L|KGS?|PCS|PIECES|NOS)\b", re.I)
# A line in litres or kg already says how much came.
MEASURED = re.compile(r"^(LIT|LTR|KG|KILO|GRAM)", re.I)


def _never_blocks(fn):
	"""An error in a warning is logged; the bill or item still saves."""
	@wraps(fn)
	def safe(*args):
		try:
			return fn(*args)
		except Exception:
			frappe.log_error(title="Bill check failed")
			return []
	return safe


def pack_size(item_name):
	"""The pack size a name states ("18 LTR"), or None."""
	size = SIZE.search(item_name or "")
	return size.group(0) if size and CONTAINER.search(item_name) else None


@_never_blocks
def line_warnings(rows):
	"""rows: [{item_code, uom, factor (stock units in one uom), rate (per stock unit)}]"""
	usual = average_rates(list({r["item_code"] for r in rows if r["item_code"]}))
	out = []
	for r in rows:
		item = r["item_code"] and frappe.get_cached_value(
			"Item", r["item_code"], ["item_name", "stock_uom", "is_stock_item"], as_dict=True)
		if not item or not item.is_stock_item:   # expenses have no usual rate
			continue
		amount, qty = usual.get(r["item_code"], (0, 0))
		avg = amount / qty if qty > 0 else 0
		rate = flt(r["rate"])
		if avg > 0 and rate > 0 and (rate >= avg * TIMES or rate <= avg / TIMES):
			out.append(_("{0}: {1} per {2}, usually about {3}. Check the rate and the unit.").format(
				item.item_name, flt(rate, 4), item.stock_uom, flt(avg, 4)))
		size = pack_size(item.item_name)
		if size and flt(r["factor"]) == 1 and not MEASURED.match(r["uom"] or ""):
			out.append(_("{0}: the name says {1}, but 1 {2} is counted as 1 {3}. Check the unit.").format(
				item.item_name, size, r["uom"], item.stock_uom))
	return list(dict.fromkeys(out))


def _doc_rows(doc):
	return [{"item_code": d.item_code, "uom": d.uom, "factor": d.conversion_factor,
	         "rate": flt(d.base_net_amount) / flt(d.stock_qty) if flt(d.stock_qty) else 0} for d in doc.items]


@frappe.whitelist()
def check_bill(items=None, name=None):
	"""Warnings for a saved bill (name), or for the New Purchase Invoice form's lines."""
	if name:
		doc = frappe.get_doc("Purchase Invoice", name)
		doc.check_permission("read")
		return line_warnings(_doc_rows(doc))
	frappe.has_permission("Purchase Invoice", "create", throw=True)
	from a3_trading_management.api.buying import _item_uoms

	rows = []
	for d in json.loads(items or "[]"):
		factor = flt(_item_uoms(d["item_code"])[1].get(d.get("uom")))
		rows.append({"item_code": d["item_code"], "uom": d.get("uom"), "factor": factor,
		             "rate": flt(d.get("rate")) / factor if factor else 0})
	return line_warnings(rows)


@_never_blocks
def item_warning(doc):
	"""The name states a pack, but no unit on the item holds more than 1."""
	size = doc.is_stock_item and pack_size(doc.item_name)
	if not size or any(flt(u.conversion_factor) not in (0, 1) for u in doc.get("uoms") or []):
		return []
	return [_("{0}: the name says {1}, but no unit on the item says how many {2} are in one pack. "
	         "Add it in the item's UOM table, or each pack is counted as 1.").format(
		doc.item_name, size, doc.stock_uom)]


def _show(lines):
	if lines:
		frappe.msgprint("<br>".join(frappe.utils.escape_html(w) for w in lines),
		                title=_("Please check"), indicator="orange")


def purchase_invoice_validate(doc, method=None):
	if not doc.get("is_return"):
		_show(line_warnings(_doc_rows(doc)))


def item_validate(doc, method=None):
	_show(item_warning(doc))
