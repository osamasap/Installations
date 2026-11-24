"""Per-collector cash reconciliation / handover.

The cashier picks ONE collector (technician/driver). The screen shows
that collector and ALL his outstanding Field Receipts (collected but
not yet settled) with the total he holds. When the cashier receives the
cash and confirms, every outstanding receipt is settled at once: for
each receipt the existing settle_receipt creates its Payment Entry, the
entry is submitted, and the receipt is submitted. The money lands in
the custody cash account and the collector's outstanding becomes zero.

This reuses the existing settlement building blocks — no new accounting
posting is invented. A receipt's payment_entry is unique, so one
Payment Entry is created per receipt (the existing settle_receipt
pattern); the reconciliation is the batch that runs that pattern for
all of one collector's open receipts. If any step fails, the whole
request rolls back, so a partial reconciliation cannot happen.

It respects the Closed-WO lock: it settles receipts that were created
BEFORE their Work Order closed (the receipt validate allows an existing
draft receipt on a Closed WO to be settled), but it never creates a new
receipt on a Closed/Cancelled WO and never modifies a Closed WO.
"""

import frappe
from frappe import _
from frappe.utils import flt


CASHIER_ROLES = ("System Manager", "Installation Manager", "Accounts User", "Accounts Manager")


def _require_cashier():
	if not (set(frappe.get_roles()) & set(CASHIER_ROLES)):
		frappe.throw(_("Only a cashier or installation manager can reconcile a collector's cash."), frappe.PermissionError)


def _outstanding_receipts(collector):
	"""Draft Field Receipts for one collector (collected, not yet settled)."""
	return frappe.get_all("Installation Field Receipt",
		filters={"collector": collector, "docstatus": 0},
		fields=["name", "work_order", "receipt_date", "amount", "mode_of_payment"],
		order_by="receipt_date asc, name asc")


@frappe.whitelist()
def get_outstanding(collector):
	"""Outstanding receipts + total for one collector (the reconcile screen)."""
	_require_cashier()
	member = frappe.db.get_value("Installation Team Member", collector,
		["member_name", "role"], as_dict=True)
	if not member:
		frappe.throw(_("Select a valid team member."))
	receipts = _outstanding_receipts(collector)
	for row in receipts:
		row["customer"] = frappe.db.get_value(
			"Installation Work Order", row["work_order"], "customer")
	return {
		"collector": collector,
		"collector_name": member["member_name"],
		"role": member["role"],
		"receipts": receipts,
		"total": sum(flt(row["amount"]) for row in receipts),
		"count": len(receipts),
	}


@frappe.whitelist(methods=["POST"])
def reconcile_collector(collector):
	"""Receive a collector's cash and settle ALL his outstanding receipts at once."""
	_require_cashier()
	member = frappe.db.get_value("Installation Team Member", collector, "member_name")
	if not member:
		frappe.throw(_("Select a valid team member."))
	receipts = _outstanding_receipts(collector)
	if not receipts:
		frappe.throw(_("There are no outstanding receipts for this collector."))
	from installations.installations.doctype.installation_field_receipt.installation_field_receipt import (
		settle_receipt,
	)

	settled = []
	payment_entries = []
	for row in receipts:
		# Existing settlement path, one receipt at a time: it creates the
		# Payment Entry draft and links it to the receipt.
		result = settle_receipt(row["name"])
		pe_name = result["payment_entry"]
		# Submit the Payment Entry, then submit the receipt. If any step
		# throws, the whole request rolls back, so a partial
		# reconciliation cannot happen.
		payment = frappe.get_doc("Payment Entry", pe_name)
		payment.submit()
		receipt = frappe.get_doc("Installation Field Receipt", row["name"])
		receipt.submit()
		settled.append(row["name"])
		payment_entries.append(pe_name)
	return {
		"collector": collector,
		"collector_name": member,
		"total": sum(flt(row["amount"]) for row in receipts),
		"count": len(settled),
		"receipts": settled,
		"payment_entries": payment_entries,
	}
