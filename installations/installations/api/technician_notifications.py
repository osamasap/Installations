"""Notifications for the field team (Osama, 2026-12-01).

The technician's Work Order list shows a notifications panel above
the cash card with every important event about HIS work orders:

- a new order assigned to him (or an order reassigned to him),
- a payment received on his order,
- the receipt of the money approved (the receipt Payment Entry
  submitted by Accounts).

Each event creates a Notification Log for the technician's login
user (document_type = Installation Work Order, so the panel can
filter to work-order events only). The panel reads them back via
get_my_notifications() and marks them read as the technician opens
them.
"""

import frappe
from frappe import _
from frappe.utils import flt

WORK_ORDER_DOCTYPE = "Installation Work Order"


def _fmt_amount(amount, currency=None):
	"""A plain number + the Company currency code for a subject."""
	from installations.installations.setup import config

	currency = currency or config.company_currency()
	label = _(currency) if currency else ""
	return ("{:,.2f} {}".format(flt(amount), label)).strip()


def login_users_for_members(members):
	"""Login users (User names, which are emails) for Installation
	Team Member names: the member's own login_user, else the user of
	its linked Employee. Members with no login anywhere are skipped."""
	users = set()
	for member in members or []:
		if not member:
			continue
		login_user, employee = frappe.db.get_value(
			"Installation Team Member", member, ["login_user", "employee"]
		) or (None, None)
		user = login_user
		if not user and employee:
			user = frappe.db.get_value("Employee", employee, "user_id")
		if user and user not in ("Guest", "Administrator"):
			users.add(user)
	return users


def notify_users(users, subject, work_order, exclude_user=None):
	"""Create a Notification Log for each given login user. The actor
	is never notified of their own action. The log's after_insert
	publishes a realtime "notification" event to that user, so the
	Desk bell updates without a refresh (and the sound hook beeps)."""
	users = {u for u in users or [] if u and u not in ("Guest", "Administrator")}
	if exclude_user:
		users.discard(exclude_user)
	if not users:
		return
	from frappe.desk.doctype.notification_log.notification_log import (
		make_notification_logs,
	)

	make_notification_logs(
		{
			"subject": subject,
			"type": "Alert",
			"document_type": WORK_ORDER_DOCTYPE,
			"document_name": work_order,
			"from_user": frappe.session.user,
		},
		list(users),
	)


def notify_members(members, subject, work_order, exclude_user=None):
	"""Create a Notification Log for each login user behind the given
	team members. The actor is never notified of their own action."""
	notify_users(
		login_users_for_members(members), subject, work_order, exclude_user=exclude_user
	)


def team_members_of(work):
	"""The set of Installation Team Member names on a Work Order
	document (any of the three team columns)."""
	members = set()
	for row in work.get("team") or []:
		for field in ("technician", "driver", "assistant"):
			if row.get(field):
				members.add(row.get(field))
	return members


def notify_team(work, subject, exclude_user=None):
	"""Notify the whole crew of a Work Order (a document or its name)."""
	if isinstance(work, str):
		work = frappe.get_doc(WORK_ORDER_DOCTYPE, work)
	notify_members(team_members_of(work), subject, work.name, exclude_user=exclude_user)


def find_work_order_for_payment(payment):
	"""The Installation Work Order a receipt Payment Entry belongs to,
	or None when the payment has nothing to do with installations.

	The collections vouchers carry the work order name as reference_no;
	the field-receipt settlements carry the receipt name; the references
	carry the Sales Invoice (custom_installation_work_order) or the
	Sales Order the order was created from.
	"""
	ref = payment.get("reference_no")
	if ref:
		if frappe.db.exists(WORK_ORDER_DOCTYPE, ref):
			return ref
		work_order = frappe.db.get_value("Installation Field Receipt", ref, "work_order")
		if work_order:
			return work_order
	for row in payment.get("references") or []:
		if row.reference_doctype == "Sales Invoice":
			work_order = frappe.db.get_value(
				"Sales Invoice", row.reference_name, "custom_installation_work_order"
			)
			if work_order:
				return work_order
		elif row.reference_doctype == "Sales Order":
			work_order = frappe.db.get_value(
				WORK_ORDER_DOCTYPE, {"sales_order": row.reference_name}, "name"
			)
			if work_order:
				return work_order
	return None


def notify_money_receipt_approved(payment):
	"""Payment Entry on_submit hook (hooks.py): the receipt of the money
	is approved — Accounts submitted the receipt Payment Entry. Notify
	the work-order crew. Payments with no installation work order
	(Taher, suppliers, ...) are ignored."""
	if payment.get("payment_type") != "Receive":
		return
	work_order = find_work_order_for_payment(payment)
	if not work_order:
		return
	amount = _fmt_amount(
		payment.get("received_amount") or payment.get("paid_amount"),
		payment.get("paid_to_account_currency") or payment.get("paid_from_account_currency"),
	)
	notify_team(
		work_order,
		_("Receipt of {0} approved for work order {1}").format(amount, work_order),
		exclude_user=frappe.session.user,
	)


@frappe.whitelist()
def get_my_notifications():
	"""The logged-in user's recent work-order notifications, newest
	first, for the panel above the cash card on the Work Order list."""
	user = frappe.session.user
	if user in ("Guest", "Administrator"):
		return {"notifications": [], "unread": 0}
	logs = frappe.get_all(
		"Notification Log",
		filters={"for_user": user, "document_type": WORK_ORDER_DOCTYPE},
		fields=["name", "subject", "document_name", "creation", "read"],
		order_by="creation desc",
		limit=10,
	)
	unread = frappe.db.count(
		"Notification Log",
		{"for_user": user, "document_type": WORK_ORDER_DOCTYPE, "read": 0},
	)
	return {"notifications": logs, "unread": unread}


@frappe.whitelist(methods=["POST"])
def mark_notification_read(name):
	"""Mark one notification read (the technician opened it)."""
	log = frappe.get_doc("Notification Log", name)
	if log.for_user != frappe.session.user:
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	frappe.db.set_value("Notification Log", name, "read", 1)
	return True


@frappe.whitelist(methods=["POST"])
def mark_all_notifications_read():
	"""Mark all of the user's work-order notifications read."""
	user = frappe.session.user
	if user in ("Guest", "Administrator"):
		return 0
	frappe.db.sql(
		"""UPDATE `tabNotification Log` SET `read` = 1
		WHERE for_user = %s AND document_type = %s AND `read` = 0""",
		(user, WORK_ORDER_DOCTYPE),
	)
	return True
