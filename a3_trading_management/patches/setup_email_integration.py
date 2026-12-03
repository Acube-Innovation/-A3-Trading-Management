"""Set up ERP email on migrate: Microsoft 365 Connected App, the info@redlines.ae
(default sender) and redline@emirates.net.ae email accounts, and the RLI email
templates. See integrations/email_setup.py.

Secrets are not in code. If `m365_client_secret` / `etisalat_password` are in
site_config (or the matching env vars are set) they are used; otherwise enter
them afterwards in Connected App "Microsoft 365" and Email Account
"Redlines Etisalat". Then click Authorize API Access on Email Account
"Redlines Trading" and sign in as info@redlines.ae.
"""

from a3_trading_management.integrations.email_setup import setup


def execute():
	setup()
