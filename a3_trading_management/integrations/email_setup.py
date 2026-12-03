"""Outgoing email setup for Redlines: Microsoft 365 (info@redlines.ae, OAuth) + Etisalat.

Idempotent — safe to run on any site (local or production) and to re-run.
Runs automatically on `bench migrate` (patch setup_email_integration), or by hand:

    bench --site <site> execute a3_trading_management.integrations.email_setup.setup

Secrets are optional; each is read from an environment variable or site_config key
and, when absent, left unchanged (enter it later in the form instead):
    M365_CLIENT_SECRET / m365_client_secret   -> Connected App "Microsoft 365" > Client Secret
    ETISALAT_PASSWORD  / etisalat_password    -> Email Account "Redlines Etisalat" > Password

The Redirect URI is built from the site's host_name, so set host_name (https) first, or
re-save the Connected App after setting it. Add the printed Redirect URI in Entra >
App registrations > Redlines ERP > Authentication, then open Email Account
"Redlines Trading" and click "Authorize API Access", signing in as info@redlines.ae.
"""

import os

import frappe
from frappe.integrations.doctype.connected_app.connected_app import has_token
from frappe.utils.password import get_decrypted_password

M365_TENANT_ID = "a13d6d3a-0eeb-414a-bba2-7898ae48d8cf"
M365_CLIENT_ID = "4cfb49dd-fe7a-4403-bb79-739908f4338f"
M365_PROVIDER = "Microsoft 365"
M365_SCOPES = (
	"https://outlook.office.com/SMTP.Send",
	"https://outlook.office.com/IMAP.AccessAsUser.All",
	"offline_access",
	"openid",
	"email",
)


def setup():
	app_name = _connected_app()
	_m365_account(app_name)
	_etisalat_account()
	setup_email_templates()
	frappe.db.commit()

	redirect = frappe.db.get_value("Connected App", app_name, "redirect_uri")
	print(f"Site URL      : {frappe.utils.get_url()}")
	print(f"Redirect URI  : {redirect}")
	print("Next: add the Redirect URI in Entra, then Email Account 'Redlines Trading' > Authorize API Access")


def _secret(env_key):
	return os.environ.get(env_key) or frappe.conf.get(env_key.lower())


def _connected_app():
	# Microsoft's endpoints are fixed per tenant; written out rather than fetched so
	# the setup needs no network access (it runs inside `bench migrate`).
	base = f"https://login.microsoftonline.com/{M365_TENANT_ID}"
	name = frappe.db.get_value("Connected App", {"provider_name": M365_PROVIDER})
	app = frappe.get_doc("Connected App", name) if name else frappe.new_doc("Connected App")
	app.update(
		{
			"provider_name": M365_PROVIDER,
			"openid_configuration": f"{base}/v2.0/.well-known/openid-configuration",
			"client_id": M365_CLIENT_ID,
			"authorization_uri": f"{base}/oauth2/v2.0/authorize",
			"token_uri": f"{base}/oauth2/v2.0/token",
			"userinfo_uri": "https://graph.microsoft.com/oidc/userinfo",
		}
	)
	if secret := _secret("M365_CLIENT_SECRET"):
		app.client_secret = secret
	app.set("scopes", [{"scope": s} for s in M365_SCOPES])
	app.save(ignore_permissions=True)
	return app.name


def _m365_account(connected_app):
	_upsert_email_account(
		"Redlines Trading",
		{
			"email_id": "info@redlines.ae",
			"auth_method": "OAuth",
			"connected_app": connected_app,
			"connected_user": "Administrator",
			"backend_app_flow": 0,
			"smtp_server": "smtp.office365.com",
			"smtp_port": 587,
			"use_tls": 1,
			"use_ssl_for_outgoing": 0,
			"default_outgoing": 1,
			"always_use_account_name_as_sender_name": 1,
		},
	)


def _etisalat_account():
	values = {
		"email_id": "redline@emirates.net.ae",
		"auth_method": "Basic",
		"smtp_server": "smtp.emirates.net.ae",
		"smtp_port": 465,
		"use_tls": 0,
		"use_ssl_for_outgoing": 1,
		"default_outgoing": 0,
		"always_bcc": "redline@emirates.net.ae",
	}
	name = "Redlines Etisalat"
	if pwd := _secret("ETISALAT_PASSWORD"):
		values["password"] = pwd
	elif not (
		frappe.db.exists("Email Account", name)
		and get_decrypted_password("Email Account", name, "password", raise_exception=False)
	):
		# No password yet: create it switched off. Enter the password in the form,
		# then tick Enable Outgoing.
		values["enable_outgoing"] = 0
	_upsert_email_account(name, values)


def _upsert_email_account(name, values):
	exists = frappe.db.exists("Email Account", name)
	doc = frappe.get_doc("Email Account", name) if exists else frappe.new_doc("Email Account")
	doc.update(
		{
			"email_account_name": name,
			"enable_incoming": 0,
			"enable_outgoing": 1,
			"always_use_account_email_id_as_sender": 1,
			**values,
		}
	)
	# Only one account may be the default sender.
	if doc.default_outgoing:
		frappe.db.set_value("Email Account", {"name": ["!=", name], "default_outgoing": 1}, "default_outgoing", 0)
	# Frappe tests the SMTP login when saving an existing OAuth account, which fails
	# until "Authorize API Access" has been done — update fields directly in that case.
	if exists and doc.auth_method == "OAuth" and not has_token(doc.connected_app, doc.connected_user):
		doc.db_update()
	else:
		doc.save(ignore_permissions=True)


# ---------------------------------------------------------------------------
# Email templates — one per document that is emailed to a customer or supplier.
# Set as each doctype's default, so Desk's email dialog and the portal's Email
# button both open pre-filled. Placeholders are the document's own fields.
# ---------------------------------------------------------------------------

_MONEY = "{{ frappe.utils.fmt_money(grand_total, currency=currency) }}"
_DATE = "{{ frappe.utils.formatdate(%s) }}"
_SIGN = "<p>Kind regards,<br>{{ company }}</p>"

EMAIL_TEMPLATES = {
	"Quotation": (
		"Quotation {{ name }} from {{ company }}",
		"<p>Dear {{ customer_name or party_name }},</p>"
		"<p>Thank you for your enquiry. Please find attached our quotation <b>{{ name }}</b> dated "
		+ _DATE % "transaction_date" + " for " + _MONEY + ".</p>"
		"{% if valid_till %}<p>This quotation is valid until " + _DATE % "valid_till" + ".</p>{% endif %}"
		"<p>Please let us know if you have any questions or would like to proceed.</p>" + _SIGN,
	),
	"Sales Order": (
		"Order Confirmation {{ name }} - {{ company }}",
		"<p>Dear {{ customer_name }},</p>"
		"<p>Thank you for your order. Please find attached our order confirmation <b>{{ name }}</b> dated "
		+ _DATE % "transaction_date" + " for " + _MONEY + ".</p>"
		"{% if delivery_date %}<p>Expected delivery: " + _DATE % "delivery_date" + ".</p>{% endif %}" + _SIGN,
	),
	"Delivery Note": (
		"Delivery Note {{ name }} - {{ company }}",
		"<p>Dear {{ customer_name }},</p>"
		"<p>Please find attached delivery note <b>{{ name }}</b> dated " + _DATE % "posting_date" + ".</p>"
		"<p>Kindly sign and return a copy on receipt of the goods.</p>" + _SIGN,
	),
	"Sales Invoice": (
		"Tax Invoice {{ name }} - {{ company }}",
		"<p>Dear {{ customer_name }},</p>"
		"<p>Please find attached tax invoice <b>{{ name }}</b> dated " + _DATE % "posting_date"
		+ " for " + _MONEY + ".</p>"
		"{% if due_date %}<p>Payment is due by " + _DATE % "due_date" + ".</p>{% endif %}"
		"<p>Thank you for your business.</p>" + _SIGN,
	),
	"Purchase Order": (
		"Purchase Order {{ name }} - {{ company }}",
		"<p>Dear {{ supplier_name }},</p>"
		"<p>Please find attached our purchase order <b>{{ name }}</b> dated " + _DATE % "transaction_date"
		+ " for " + _MONEY + ".</p>"
		"{% if schedule_date %}<p>Required by: " + _DATE % "schedule_date" + ".</p>{% endif %}"
		"<p>Kindly confirm receipt and the expected delivery date.</p>" + _SIGN,
	),
	"Purchase Receipt": (
		"Goods Received Note {{ name }} - {{ company }}",
		"<p>Dear {{ supplier_name }},</p>"
		"<p>Please find attached goods received note <b>{{ name }}</b> dated " + _DATE % "posting_date"
		+ " for the goods delivered to us.</p>" + _SIGN,
	),
	"Purchase Invoice": (
		"Purchase Invoice {{ name }} - {{ company }}",
		"<p>Dear {{ supplier_name }},</p>"
		"<p>Please find attached our record <b>{{ name }}</b>{% if bill_no %} of your invoice {{ bill_no }}{% endif %}"
		" dated " + _DATE % "posting_date" + " for " + _MONEY + ".</p>" + _SIGN,
	),
	"Payment Entry": (
		"Payment {{ name }} - {{ company }}",
		"<p>Dear {{ party_name }},</p>"
		"<p>Please find attached payment voucher <b>{{ name }}</b> dated " + _DATE % "posting_date"
		+ " for {{ frappe.utils.fmt_money(paid_amount, currency=paid_from_account_currency) }}"
		"{% if reference_no %} (reference {{ reference_no }}){% endif %}.</p>" + _SIGN,
	),
}


def setup_email_templates():
	for doctype, (subject, body) in EMAIL_TEMPLATES.items():
		name = f"RLI {doctype}"
		tpl = frappe.get_doc("Email Template", name) if frappe.db.exists("Email Template", name) else frappe.new_doc("Email Template")
		tpl.update({"name": name, "subject": subject, "use_html": 1, "response_html": body})
		tpl.save(ignore_permissions=True) if not tpl.is_new() else tpl.insert(ignore_permissions=True)
		frappe.make_property_setter(
			{"doctype": doctype, "doctype_or_field": "DocType", "property": "default_email_template", "value": name},
			validate_fields_for_doctype=False,
		)
	frappe.clear_cache()
