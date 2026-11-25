"""API endpoints for Installation Work Order (schedule map + list)."""

import frappe
from frappe.utils import cint, getdate

from installations.installations.api.geocoding import parse_geolocation_value
from installations.installations.api.schedule_access import (
	get_allowed_work_order_names,
)

# "Done - Pending Approval" is still in progress (not closed), so it is
# shown with the open orders. Cancelled orders are never shown.
OPEN_WORK_ORDER_STATUSES = ["Open", "Assigned", "In Progress", "Done - Pending Approval"]
COMPLETED_WORK_ORDER_STATUSES = ["Closed"]


def _candidate_orders(statuses, from_date=None, to_date=None):
	"""Work Orders in the range that the current user may see.

	A work order counts for the range when its scheduled date is inside
	it — or, when it has no scheduled date yet, when it was created
	inside it, so unscheduled orders are not invisible. (There is no
	posting_date field on the Work Order.) Scope: managers see all,
	team members see their assigned orders, area responsibles see
	their area's orders, anyone else sees nothing.
	"""
	filters = {"status": ["in", statuses]}
	or_filters = None
	if from_date or to_date:
		lo = getdate(from_date) if from_date else getdate("2000-01-01")
		hi = getdate(to_date) if to_date else getdate("2999-12-31")
		or_filters = [
			{"scheduled_date": ["between", [lo, hi]]},
			{
				"scheduled_date": ["is", "not set"],
				"creation": ["between", [f"{lo} 00:00:00", f"{hi} 23:59:59"]],
			},
		]

	allowed = get_allowed_work_order_names()
	if allowed is not None:
		if not allowed:
			return []
		filters["name"] = ["in", allowed]

	return frappe.get_all(
		"Installation Work Order",
		filters=filters,
		or_filters=or_filters,
		fields=[
			"name",
			"customer",
			"status",
			"service_area",
			"service_item",
			"service_item_name",
			"scheduled_date",
		],
		order_by="scheduled_date desc",
		limit_page_length=200,
	)


def _work_orders_for_map(statuses, from_date=None, to_date=None):
	"""Core for the schedule-map work order endpoint.

	Returns Installation Work Orders whose status is in `statuses` (and
	whose scheduled_date falls in the optional from/to range) that resolve
	to map coordinates. Location is resolved from the work order's own
	Location (Geolocation) field first, then from its linked Service
	Area's location. Only work orders that resolve to coordinates are
	returned.
	"""
	orders = _candidate_orders(statuses, from_date, to_date)

	result = []
	for order in orders:
		coords = None
		try:
			doc = frappe.get_doc("Installation Work Order", order.name)
		except Exception:
			continue

		# 1) The work order's own Location field (Geolocation)
		try:
			coords = parse_geolocation_value(getattr(doc, "location", None))
		except Exception:
			coords = None

		# 2) Fall back to the Installation Service Area's location
		if not coords and doc.service_area:
			try:
				area = frappe.get_doc("Installation Service Area", doc.service_area)
				coords = parse_geolocation_value(getattr(area, "location", None))
			except Exception:
				coords = None

		if not coords:
			continue

		lat, lng = coords
		result.append(
			{
				"name": order.name,
				"customer": order.customer,
				"status": order.status,
				"service_area": order.service_area,
				"service_item": order.service_item,
				"service_item_name": order.service_item_name,
				"team": _team_summary(doc),
				"scheduled_date": str(order.scheduled_date)
				if order.scheduled_date
				else None,
				"lat": lat,
				"lng": lng,
			}
		)

	return result


def _team_summary(doc):
	"""The crew of a Work Order as a short list of {member, role} dicts."""
	from installations.installations.doctype.installation_work_order.installation_work_order import (
		team_assignments,
	)

	return [
		{"member": row.member_name or row.team_member, "role": row.role}
		for row in team_assignments(doc)
	]


@frappe.whitelist()
def get_work_orders_for_map(from_date=None, to_date=None, include_open=1, include_completed=0):
	"""Return Installation Work Orders matching the schedule-map filter.

	Args:
		from_date / to_date: scheduled_date range (YYYY-MM-DD). When
			omitted, no date filter is applied. Orders with no scheduled
			date yet count by their creation date.
		include_open: include open work orders (status not Closed/Cancelled:
			Open, Assigned, In Progress, Done - Pending Approval).
		include_completed: include work orders with status Closed.
		When neither box is checked, returns [].
	"""
	statuses = []
	if cint(include_open):
		statuses += OPEN_WORK_ORDER_STATUSES
	if cint(include_completed):
		statuses += COMPLETED_WORK_ORDER_STATUSES
	if not statuses:
		return []
	return _work_orders_for_map(statuses, from_date, to_date)


@frappe.whitelist()
def get_unlocated_work_order_count(from_date=None, to_date=None, include_open=1, include_completed=0):
	"""Number of visible Work Orders in the range with no Location set.

	Counts by the Work Order's OWN Location field only (not the Service
	Area fallback the map uses), so the count matches exactly the native
	Work Order list filtered by "Location is not set" — which is where
	the count links to. Same date range, statuses and scoping as
	get_work_orders_for_map. When neither box is checked, returns 0.
	"""
	statuses = []
	if cint(include_open):
		statuses += OPEN_WORK_ORDER_STATUSES
	if cint(include_completed):
		statuses += COMPLETED_WORK_ORDER_STATUSES
	if not statuses:
		return 0
	count = 0
	for order in _candidate_orders(statuses, from_date, to_date):
		try:
			doc = frappe.get_doc("Installation Work Order", order.name)
		except Exception:
			continue
		try:
			coords = parse_geolocation_value(getattr(doc, "location", None))
		except Exception:
			coords = None
		if not coords:
			count += 1
	return count


@frappe.whitelist()
def get_open_work_order_count():
	"""Number of open Installation Work Orders the current user may see.

	Open = status in OPEN_WORK_ORDER_STATUSES (Open, Assigned, In Progress,
	Done - Pending Approval). Managers see all open orders; a team member
	sees only the orders they are on the team of; anyone else sees 0.
	Feeds the open-count badge on the Work Order shortcut row.
	"""
	allowed = get_allowed_work_order_names()
	if allowed is not None and not allowed:
		return 0
	filters = {"status": ["in", OPEN_WORK_ORDER_STATUSES]}
	if allowed is not None:
		filters["name"] = ["in", allowed]
	return frappe.db.count("Installation Work Order", filters)


@frappe.whitelist()
def get_work_orders_for_schedule(limit_page_length=50):
	"""Installation Work Orders for the schedule list, scoped to the user.

	Same scoping as the map endpoint, but work orders without a location
	are included too (unlike the map endpoint).
	"""
	filters = {}
	allowed = get_allowed_work_order_names()
	if allowed is not None:
		if not allowed:
			return []
		filters["name"] = ["in", allowed]
	orders = frappe.get_all(
		"Installation Work Order",
		filters=filters,
		fields=[
			"name",
			"customer",
			"status",
			"service_area",
			"service_item",
			"service_item_name",
			"scheduled_date",
		],
		order_by="scheduled_date desc",
		limit_page_length=cint(limit_page_length) or 50,
	)
	# Attach the crew (member name + role) so the list shows who is on it.
	from installations.installations.doctype.installation_work_order.installation_work_order import (
		team_assignments,
	)

	for order in orders:
		rows = frappe.get_all(
			"Installation Work Order Team",
			filters={"parent": order.name, "parenttype": "Installation Work Order"},
			fields=[
				"technician",
				"technician_name",
				"driver",
				"driver_name",
				"assistant",
				"assistant_name",
			],
			order_by="idx",
		)
		order["team"] = [
			{"member": row.member_name, "role": row.role}
			for row in team_assignments(frappe._dict(team=rows))
		]
	return orders
