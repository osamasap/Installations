"""Helpers for Installation Work Orders linked to Sales Invoices.

Note: Work Orders are NOT created from Sales Invoices. The cycle starts
from a Sales Order (automatic trigger, see api/sales_order.py) or from an
external request (manual Work Order). The function that used to create
Work Orders from a submitted Sales Invoice was removed 2026-11-24; it
was dead code (never wired in hooks.py).
"""

import frappe

from installations.installations.api.customer_mobile import _get_customer_mobiles


def _customer_mobiles(customer_name):
	"""(mobile_1, mobile_2) for a Customer.

	Prefers the Customer's custom_mobile_1 / custom_mobile_2, falling
	back to the legacy mobile (Customer.mobile_no). Used by the Work
	Order creation path so both mobiles travel onto the Work Order.
	"""
	return _get_customer_mobiles(customer_name)


def _customer_phone_and_address(customer_name):
	"""Best-effort customer phone + address text from the Customer record.

	Returns (phone, address_text, location_geojson_or_None). The location
	comes from the customer's primary address when that address carries a
	Geolocation value; standard Address has none, so it is usually None.
	"""
	phone = ""
	address_text = ""
	location = None
	if not customer_name:
		return phone, address_text, location
	try:
		customer = frappe.get_doc("Customer", customer_name)
	except Exception:
		return phone, address_text, location

	phone, _phone2 = _get_customer_mobiles(customer_name)
	if not phone:
		phone = getattr(customer, "phone", "") or ""

	# Addresses linked to this Customer (via Dynamic Link); prefer the
	# primary one.
	address_name = None
	linked = frappe.get_all(
		"Dynamic Link",
		filters={
			"link_doctype": "Customer",
			"link_name": customer_name,
			"parenttype": "Address",
		},
		fields=["parent"],
		order_by="modified desc",
	)
	for row in linked:
		name = row.parent
		if frappe.db.get_value("Address", name, "is_primary_address"):
			address_name = name
			break
	if not address_name and linked:
		address_name = linked[0].parent
	if address_name:
		try:
			from frappe.contacts.doctype.address.address import (
				get_address_display,
			)

			address_text = get_address_display(address_name) or ""
		except Exception:
			address_text = ""
		try:
			addr = frappe.get_doc("Address", address_name)
			location = getattr(addr, "location", None) or None
		except Exception:
			location = None

	return phone, address_text, location
