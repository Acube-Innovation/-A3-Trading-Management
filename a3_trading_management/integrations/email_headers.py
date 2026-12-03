"""Clean up outgoing email headers that make Microsoft 365 silently drop mail.

Registered as the `make_email_body_message` hook, which Frappe calls for every
outgoing email after its headers are built.

Two headers Frappe can produce that M365 outbound filtering treats as spam:
- Message-Id built from the site name (e.g. ``@redlines_trading``), which is not a
  valid domain when the site is not named after one.
- Reply-To / X-Original-From set to a placeholder address such as the default
  ``admin@example.com`` of the Administrator user.
"""

import email.utils
import re

PLACEHOLDER_DOMAINS = {"example.com", "example.org", "example.net", "localhost"}
_VALID_DOMAIN = re.compile(r"^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$", re.I)


def clean_headers(email_obj):
	msg = email_obj.msg_root
	sender_domain = _domain(email.utils.parseaddr(msg.get("From", ""))[1])
	if not sender_domain:
		return

	msg_id = msg.get("Message-Id")
	if msg_id:
		local, _, domain = msg_id.strip("<> ").rpartition("@")
		if local and not _VALID_DOMAIN.match(domain):
			email_obj.set_header("Message-Id", f"<{local}@{sender_domain}>")

	if _is_placeholder(msg.get("Reply-To")):
		email_obj.set_header("Reply-To", msg.get("From"))
	if _is_placeholder(msg.get("X-Original-From")):
		del msg["X-Original-From"]


def _domain(address):
	return address.rpartition("@")[2].lower() if "@" in (address or "") else ""


def _is_placeholder(header_value):
	if not header_value:
		return False
	return _domain(email.utils.parseaddr(header_value)[1]) in PLACEHOLDER_DOMAINS
