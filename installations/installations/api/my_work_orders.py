"""API endpoints for the "My Work Orders" technician page.

The page (``/installations/my-work-orders``) shows a technician / driver /
assistant only the Installation Work Orders they are on the team of (any
role), ordered by scheduled date, soonest first. A manager (Administrator,
System Manager, Installation Manager) sees every Work Order.

Scoping reuses ``get_allowed_work_order_names`` from schedule_access.py —
the same helper the schedule page uses — so the two pages never disagree
about who may see what.

The page also lets the crew member write the Installation Report for a
Work Order and close the Work Order (status "Done - Pending Approval" —
the technician's close; a manager later approves / closes it). Every
write endpoint checks the caller is on the Work Order's team or is a
manager, on top of the normal DocType permissions.
"""

import frappe
from frappe import _

from installations.installations.api.geocoding import parse_geolocation_value
from installations.installations.api.schedule_access import (
	get_allowed_work_order_names,
)

# Cancelled orders are dead work: never shown on the page.
EXCLUDED_STATUSES = ["Cancelled"]


def _require_access(work_order, user=None):
	"""Throw a permission error unless `user` may see this Work Order.

	Managers (allowed == None) may see everything; everyone else must
	have the Work Order in their allowed list (team member or area
	responsible).
	"""
	user = user or frappe.session.user
	allowed = get_allowed_work_order_names(user)
	if allowed is None:
		return
	if work_order not in allowed:
		frappe.throw(
			_("You are not allowed to access this work order."),
			frappe.PermissionError,
		)


def _coordinates(doc):
	"""(lat, lng) for a Work Order: its own Location first, then its
	Service Area's location. Returns (None, None) when neither resolves.
	"""
	coords = None
	try:
		coords = parse_geolocation_value(getattr(doc, "location", None))
	except Exception:
		coords = None
	if not coords and doc.service_area:
		try:
			area = frappe.get_doc("Installation Service Area", doc.service_area)
			coords = parse_geolocation_value(getattr(area, "location", None))
		except Exception:
			coords = None
	if not coords:
		return None, None
	return coords


def _team_summary(doc):
	"""The crew of a Work Order as a short list of {member, role} dicts."""
	team = []
	for row in getattr(doc, "team", []) or []:
		name = frappe.db.get_value(
			"Installation Team Member", row.team_member, "member_name"
		)
		team.append({"member": name or row.team_member, "role": row.role})
	return team


def _latest_report(work_order):
	"""The newest Installation Report for a Work Order, or None."""
	names = frappe.get_all(
		"Installation Report",
		filters={"work_order": work_order},
		pluck="name",
		order_by="creation desc",
		limit_page_length=1,
	)
	if not names:
		return None
	return frappe.get_doc("Installation Report", names[0])


def _order_dict(doc):
	"""The fields the "My Work Orders" list shows for one Work Order.

	Deliberately no ``service_item`` (the item code, e.g. Ser_001): the
	page shows the service item by its stored name only.
	"""
	lat, lng = _coordinates(doc)
	report = _latest_report(doc.name)
	return {
		"name": doc.name,
		"customer": doc.customer,
		"status": doc.status,
		"service_area": doc.service_area,
		"service_item_name": doc.service_item_name,
		"scheduled_date": str(doc.scheduled_date) if doc.scheduled_date else None,
		"customer_phone": doc.customer_phone,
		"customer_address": doc.customer_address,
		"notes": doc.notes,
		"team": _team_summary(doc),
		"report_status": report.status if report else None,
		"lat": lat,
		"lng": lng,
	}


@frappe.whitelist()
def get_my_work_orders(from_date=None, to_date=None):
	"""Installation Work Orders for the logged-in user, soonest first.

	Managers see all (except Cancelled); anyone else sees only the
	orders in their allowed list (team member or area responsible).
	Orders without a scheduled date sort last.
	"""
	allowed = get_allowed_work_order_names()
	if allowed is not None and not allowed:
		return []

	from installations.installations.api.schedule_access import date_conditions

	conditions = [("status", "not in", EXCLUDED_STATUSES)] + date_conditions("scheduled_date", from_date, to_date)
	if allowed is not None:
		conditions.append(("name", "in", allowed))

	names = frappe.get_all(
		"Installation Work Order",
		filters=conditions,
		pluck="name",
		order_by="scheduled_date asc",
		limit_page_length=0,
	)

	orders = []
	for name in names:
		try:
			orders.append(_order_dict(frappe.get_doc("Installation Work Order", name)))
		except Exception:
			continue

	# scheduled_date asc puts NULLs first in MariaDB; the page wants
	# undated orders last, so re-sort with undated at the end.
	orders.sort(key=lambda o: (o["scheduled_date"] is None, o["scheduled_date"] or ""))
	return orders


@frappe.whitelist()
def get_work_order_detail(work_order):
	"""Full detail of one Work Order plus its latest Installation Report.

	Only for a Work Order the caller may see (team member or manager).
	"""
	_require_access(work_order)
	doc = frappe.get_doc("Installation Work Order", work_order)
	data = _order_dict(doc)
	from installations.installations.api.visit_summary import collection_options, visit_summary

	data.update(visit_summary(doc))
	from installations.installations.api.parts_handover import get_handover

	data["parts_handover"] = get_handover(doc.name)
	data["collection_options"] = collection_options(doc)
	report = _latest_report(work_order)
	if report:
		data["report"] = {
			"name": report.name,
			"status": report.status,
			"work_done": report.work_done,
			"materials_used": report.materials_used,
			"photos": report.photos,
			"technician_notes": report.technician_notes,
		}
	else:
		data["report"] = None
	return data


@frappe.whitelist()
def save_report(
	work_order,
	report_name=None,
	work_done=None,
	materials_used=None,
	photos=None,
	technician_notes=None,
):
	"""Create or update the Installation Report for a Work Order.

	With ``report_name`` the existing report is updated (it must belong
	to this Work Order); without it a new Draft report is created.
	Only a team member of the Work Order or a manager may do this.
	Returns the report name and status.
	"""
	_require_access(work_order)

	if report_name:
		report = frappe.get_doc("Installation Report", report_name)
		if report.work_order != work_order:
			frappe.throw(
				_("This report does not belong to the given work order."),
				frappe.PermissionError,
			)
	else:
		report = frappe.new_doc("Installation Report")
		report.work_order = work_order
		report.status = "Draft"

	for field, value in (
		("work_done", work_done),
		("materials_used", materials_used),
		("photos", photos),
		("technician_notes", technician_notes),
	):
		if value is not None:
			report.set(field, value)

	report.save(ignore_permissions=False)
	return {"name": report.name, "status": report.status}


@frappe.whitelist()
def close_work_order(work_order):
	"""Close a Work Order as "Done - Pending Approval" (technician close).

	Only a team member of the Work Order or a manager may do this.
	Already closed that way: no-op, returns the current status. A
	Closed or Cancelled order cannot be closed again.
	"""
	_require_access(work_order)
	doc = frappe.get_doc("Installation Work Order", work_order)
	if doc.status == "Done - Pending Approval":
		return {"name": doc.name, "status": doc.status}
	if doc.status in ("Closed", "Cancelled"):
		frappe.throw(
			_("This work order is already {0}.").format(doc.status),
			frappe.ValidationError,
		)
	doc.status = "Done - Pending Approval"
	doc.save(ignore_permissions=False)
	return {"name": doc.name, "status": doc.status}
