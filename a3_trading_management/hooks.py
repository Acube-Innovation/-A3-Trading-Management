app_name = "a3_trading_management"
app_title = "A3 Trading Management"
app_publisher = "Acube Innovations Private Limited"
app_description = "Trailer trading on ERPNext: serials and chassis numbering, buying and selling, and the workshop portal."
app_email = "admin@acube.co"
app_license = "mit"
required_apps = ["frappe", "erpnext"]

# This app is self-contained: trading and manufacturing on ERPNext, with its own
# portal (templates, stylesheet, pages). The workshop-service side of the platform
# it grew out of (job cards, appointments, estimates, telecalling, inspection,
# repair warranty) was removed on 23 Sep 2026 -- see setup/trim_to_trading.py.

# Installation
# ------------
before_install = "a3_trading_management.setup.before_install.before_install"
after_install = [
	"a3_trading_management.setup.after_install.after_install",   # roles, settings singles
	"a3_trading_management.setup.install.after_install",         # trading custom fields
]
after_migrate = "a3_trading_management.setup.install.after_migrate"

# Desk
# ----
boot_session = "a3_trading_management.api.session.boot_session"
app_include_js = ["a3_trading_management.bundle.js", "/assets/a3_trading_management/js/workshop_navbar.js"]
app_include_css = "/assets/a3_trading_management/css/workshop_navbar.css"
doctype_js = {
	"Item": "public/js/item.js",
	# "Request Deletion" on posted invoices (Invoice Deletion Request workflow).
	"Sales Invoice": ["public/js/invoice_deletion.js", "public/js/invoice_rounding.js"],
	"Purchase Invoice": ["public/js/invoice_deletion.js", "public/js/invoice_rounding.js"],
	# Print Sections: a template fills its page title and text.
	"Quotation": "public/js/print_sections.js",
	"Sales Order": "public/js/print_sections.js",
}

# Supervisor-only users get part of the portal API, with prices taken out of every
# answer. The auth hook runs on every request once the user is known.
auth_hooks = ["a3_trading_management.integrations.supervisor.block_portal_api"]
after_request = ["a3_trading_management.integrations.supervisor.scrub_portal_response"]
# Fix Message-Id / Reply-To headers that make Microsoft 365 silently drop ERP emails.
make_email_body_message = ["a3_trading_management.integrations.email_headers.clean_headers"]
# The Item form's stock levels carry valuation rates; dropped for a Supervisor.
override_whitelisted_methods = {
	"erpnext.stock.dashboard.item_dashboard.get_data":
		"a3_trading_management.integrations.supervisor.item_dashboard_data",
}

# Portal
# ------
home_page = "a3-trading"
# The vehicle register and the workshop-service screens are not part of this
# product; old links land on the portal home.
website_redirects = [
	# The portal moved from /a3-workshop to /a3-trading: old links and bookmarks
	# land on the same page under the new address.
	{"source": r"/a3-workshop(/.*)?", "target": r"/a3-trading\1"},
	{"source": r"/a3-trading/vehicles", "target": "/a3-trading"},
	{"source": r"/a3-trading/vehicle-entry", "target": "/a3-trading"},
	{"source": r"/a3-trading/vehicle-history(-detail|-handover|-print)?", "target": "/a3-trading"},
	{"source": r"/a3-trading/job-cards", "target": "/a3-trading"},
	{"source": r"/a3-trading/job-card(/.*)?", "target": "/a3-trading"},
	{"source": r"/a3-trading/front-office", "target": "/a3-trading/customers"},
	{"source": r"/a3-trading/daily-planner", "target": "/a3-trading"},
	{"source": r"/a3-trading/telecalling", "target": "/a3-trading"},
	{"source": r"/a3-trading/complaints", "target": "/a3-trading"},
	{"source": r"/a3-trading/technician-board", "target": "/a3-trading"},
	{"source": r"/a3-trading/tool-declaration", "target": "/a3-trading"},
]

# Fixtures
# --------
# Export filter only: import walks the fixtures directory. Modules match modules.txt.
TRADING_MODULES = ["A3 Trading Management", "Platform"]
fixtures = [
	{"dt": "Role", "filters": [["is_custom", "=", 1]]},
	{"dt": "Custom Field", "filters": [["module", "in", TRADING_MODULES]]},
	{"dt": "Property Setter", "filters": [["module", "in", TRADING_MODULES]]},
	{"dt": "Client Script", "filters": [["module", "in", TRADING_MODULES]]},
	{"dt": "Workflow", "filters": [["document_type", "!=", ""]]},
	{"dt": "Dashboard Chart", "filters": [["module", "in", TRADING_MODULES]]},
	{"dt": "Number Card", "filters": [["module", "in", TRADING_MODULES]]},
	{"dt": "Notification", "filters": [["module", "in", TRADING_MODULES]]},
	{"dt": "Print Format", "filters": [["module", "in", TRADING_MODULES]]},
	{"dt": "Module Def", "filters": [["app_name", "=", "a3_trading_management"]]},
]

# A Quality Inspection may reference a Work Order (the Quality screen's in-process QC).
override_doctype_class = {
	"Quality Inspection": "a3_trading_management.integrations.quality_inspection.A3QualityInspection",
}

# Jinja: {{ rli_stamp() }} prints the company stamp at the Authorized Signature.
jinja = {
	"methods": ["a3_trading_management.print_helpers.rli_stamp", "a3_trading_management.print_helpers.rli_section"],
}

# Document Events (ERPNext / core doctypes only; this app's own doctypes have controllers)
# ---------------
doc_events = {
	# Only a Super Admin submits quotations, orders, invoices, receipts, payments
	# and journals (api/submit_guard.SUPER_ADMIN_SUBMIT); drafts are open to all.
	"*": {
		"before_submit": "a3_trading_management.api.submit_guard.before_submit",
	},
	# A Sales Order made from a quotation prints the same terms / specification pages.
	"Sales Order": {
		"before_insert": "a3_trading_management.integrations.print_sections.copy_from_quotation",
		"validate": "a3_trading_management.integrations.print_sections.fill_from_templates",
	},
	"Quotation": {
		"validate": [
			"a3_trading_management.integrations.print_sections.fill_from_templates",
			"a3_trading_management.api.submit_guard.keep_supervisor_approval",
		],
		# Approved by the Super Admin: its draft Sales Order is made with it.
		"on_submit": "a3_trading_management.api.selling.order_on_quotation_submit",
	},
	# Materials never bought on a bill are costed at valuation, not 0.
	"BOM": {
		"before_validate": "a3_trading_management.api.avg_rate.bom_before_validate",
	},
	# UAE VAT 201 reads VAT Emirate (sales) and Recoverable Standard Rated
	# Expenses (purchases), which ERPNext otherwise leaves blank.
	"Sales Invoice": {
		# One draft per order / delivery line, from the portal and Desk alike.
		"before_insert": "a3_trading_management.api.selling.block_duplicate_draft",
		"validate": "a3_trading_management.integrations.uae_vat.sales_invoice_validate",
	},
	"Purchase Invoice": {
		"before_validate": [
			"a3_trading_management.integrations.uae_vat.purchase_invoice_before_validate",
			# Cut material (wire, rod): one row, one batch per piece received.
			"a3_trading_management.api.cut_material.split_receipt_rows",
		],
		"validate": [
			"a3_trading_management.integrations.uae_vat.purchase_invoice_validate",
			# Warns only: a rate far from the usual one, or a pack counted as 1.
			"a3_trading_management.api.bill_check.purchase_invoice_validate",
		],
		# A bill with no supplier invoice no, a repeated one, or stock that was never received.
		"before_submit": "a3_trading_management.integrations.uae_vat.purchase_invoice_before_submit",
		# The average purchase rate per piece, and every BOM costed from it.
		"on_submit": [
			"a3_trading_management.api.avg_rate.on_purchase_invoice_change",
			# Sheets received (Update Stock) are cut for work orders that owe them.
			"a3_trading_management.api.sheet_cut.settle_on_receipt",
		],
		"on_cancel": "a3_trading_management.api.avg_rate.on_purchase_invoice_change",
	},
	# Items are numbered from a series while Item Code stays a typeable field.
	"Item": {
		"before_naming": "a3_trading_management.integrations.item.before_naming",
		# Is Zero Rated / Is Exempt only change the VAT charged via an Item Tax Template.
		"validate": [
			"a3_trading_management.integrations.uae_vat.item_validate",
			"a3_trading_management.api.bill_check.item_validate",
		],
	},
	# Phase 2: serials are minted from Work Order events so that a work order raised
	# from the Desk, an import or the portal all behave the same way.
	"Work Order": {
		# Several work orders per Sales Order, never more than it ordered; before
		# ERPNext's own check, so the message says how many are left.
		"before_validate": "a3_trading_management.api.manufacturing.validate_so_balance",
		"validate": "a3_trading_management.api.manufacturing.stock_unit_rates",
		"after_insert": "a3_trading_management.serial_control.create_serials",
		"on_update": "a3_trading_management.serial_control.sync_stage",
		"on_submit": "a3_trading_management.serial_control.sync_stage",
		# The production stage is allow_on_submit, so advancing it on a submitted
		# work order comes through update_after_submit -- the path that matters.
		"on_update_after_submit": "a3_trading_management.serial_control.sync_stage",
		"on_cancel": "a3_trading_management.serial_control.on_work_order_cancel",
	},
	"Purchase Receipt": {
		"before_validate": "a3_trading_management.api.cut_material.split_receipt_rows",
		# Sheets received are cut for work orders that started without them, oldest first.
		"on_submit": "a3_trading_management.api.sheet_cut.settle_on_receipt",
	},
	# Task 14: a purchase order cannot go to a supplier whose papers have lapsed.
	"Purchase Order": {
		"validate": "a3_trading_management.api.buying.block_non_compliant_supplier",
	},
	# Task 9: the Manufacture entry is when the trailer really enters stock.
	"Stock Entry": {
		"before_validate": [
			"a3_trading_management.serial_control.set_stock_entry_type",
			# A Material Receipt of n sheets or bars is n batches, as on a purchase.
			"a3_trading_management.api.cut_material.split_receipt_rows",
			# Cut material: take the shortest piece long enough when none is chosen.
			"a3_trading_management.api.cut_material.apply_best_fit",
			# Sheets: only whole pieces leave a batch; sizes are cut at production (work order).
			"a3_trading_management.api.sheet_cut.guard_stock_entry",
		],
		"on_submit": [
			"a3_trading_management.serial_control.on_manufacture_entry",
			# A Material Receipt of sheets settles owed cuts too.
			"a3_trading_management.api.sheet_cut.settle_on_receipt",
		],
	},
	# Task 23: a dispatched trailer has left the yard and has a new owner.
	"Delivery Note": {
		"on_submit": "a3_trading_management.api.selling.mark_delivered",
		"on_cancel": "a3_trading_management.api.selling.unmark_delivered",
	},
	# A Supervisor's own Employee record must not limit them to themselves.
	"Employee": {
		"before_validate": "a3_trading_management.integrations.supervisor.employee_before_validate",
	},
	# Supervisor staff request: raised by the Supervisor, approved by HR.
	"Job Requisition": {
		"before_validate": "a3_trading_management.integrations.supervisor.job_requisition_before_validate",
		"validate": "a3_trading_management.integrations.supervisor.job_requisition_validate",
	},
}
