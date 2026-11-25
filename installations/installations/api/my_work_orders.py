"""API endpoints for the "My Work Orders" technician page.

The page (``/installations/my-work-orders``) shows a technician / driver /
assistant only the Installation Work Orders they are on the team of (any
role), ordered by scheduled date, soonest first. A manager (Administrator,
System Manager, Installation Manager) sees every Work Order.

Scoping reuses ``get_allowed_work_order_names`` from schedule_access.py —
the same helper the schedule page uses — so the two pages never disagree
about who may see what.

The page also lets the crew member write the work done on the Work Order
itself (work description, materials, notes, photo) and close the Work
Order (status "Done - Pending Approval" — the technician's close; a
manager later approves / closes it). Every write endpoint checks the
caller is on the Work Order's team or is a manager, on top of the normal
DocType permissions.
"""

import frappe
from frappe import _
from frappe.utils import strip_html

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
	from installations.installations.doctype.installation_work_order.installation_work_order import (
		team_assignments,
	)

	return [
		{"member": row.member_name or row.team_member, "role": row.role}
		for row in team_assignments(doc)
	]


def _work_documented(doc):
	"""True when the Work Order has a work description written on it."""
	return bool((strip_html(doc.get("work_done") or "") or "").strip())


def _order_dict(doc):
	"""The fields the "My Work Orders" list shows for one Work Order.

	Deliberately no ``service_item`` (the item code, e.g. Ser_001): the
	page shows the service item by its stored name only.
	"""
	lat, lng = _coordinates(doc)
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
		"work_documented": _work_documented(doc),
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
	"""Full detail of one Work Order, including the work done on it.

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
	data["work"] = {
		"work_done": doc.get("work_done"),
		# The technician page still shows a free-text materials note; that
		# note lives in materials_used_legacy. The item/quantity table
		# is the single posting table (used_parts) and is returned
		# separately as rows.
		"materials_used": doc.get("materials_used_legacy"),
		"materials_used_rows": [
			{"item_code": row.item_code, "qty": row.qty}
			for row in doc.get("used_parts", [])
		],
		"photos": doc.get("photos"),
		"technician_notes": doc.get("technician_notes"),
		"execution_date": str(doc.get("execution_date")) if doc.get("execution_date") else None,
	}
	return data


@frappe.whitelist()
def save_work(
	work_order,
	work_done=None,
	materials_used=None,
	photos=None,
	technician_notes=None,
	execution_date=None,
	materials_used_rows=None,
):
	"""Save the work done on a Work Order (the technician's write-up).

	Writes the fields onto the Work Order itself. Only a team member
	of the Work Order or a manager may do this.
	Returns the work order name.

	``materials_used`` (string) is the free-text materials note from the
	technician page; it is stored in materials_used_legacy. The
	item/quantity table is set via ``materials_used_rows`` (a list of
	{item_code, qty} dicts) and is saved into the single posting table
	``used_parts`` (validated against the custody warehouse on save).
	"""
	_require_access(work_order)
	doc = frappe.get_doc("Installation Work Order", work_order)
	for field, value in (
		("work_done", work_done),
		("photos", photos),
		("technician_notes", technician_notes),
		("execution_date", execution_date),
	):
		if value is not None:
			doc.set(field, value)
	if materials_used is not None:
		# Free-text note from the technician page -> legacy field.
		doc.set("materials_used_legacy", materials_used)
	if materials_used_rows is not None:
		# Item/quantity table rows (validated against custody on save)
		# go into the single posting table, used_parts.
		if isinstance(materials_used_rows, str):
			import json

			materials_used_rows = json.loads(materials_used_rows)
		doc.set("used_parts", [])
		for row in materials_used_rows or []:
			doc.append(
				"used_parts",
				{"item_code": row.get("item_code"), "qty": row.get("qty")},
			)
	doc.save(ignore_permissions=False)
	return {"name": doc.name}


@frappe.whitelist()
def start_work_order(work_order):
	"""Start work on a Work Order (technician start).

	Only a team member of the Work Order or a manager may do this.
	Moves Open/Assigned to In Progress via the workflow.
	"""
	_require_access(work_order)
	doc = frappe.get_doc("Installation Work Order", work_order)
	if doc.status == "In Progress":
		return {"name": doc.name, "status": doc.status}
	if doc.status in ("Done - Pending Approval", "Closed", "Cancelled"):
		frappe.throw(
			_("This work order is already {0}.").format(doc.status),
			frappe.ValidationError,
		)
	from frappe.model.workflow import apply_workflow

	apply_workflow(doc, "Start Work")
	return {"name": doc.name, "status": "In Progress"}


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
	# The workflow drives the status: "Finish Work" moves In Progress to
	# Done - Pending Approval (and throws a clear error from any other
	# state, e.g. an order that was never started).
	from frappe.model.workflow import apply_workflow

	apply_workflow(doc, "Finish Work")
	return {"name": doc.name, "status": "Done - Pending Approval"}
