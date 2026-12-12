"""API endpoints for Installation Work Order (schedule map + list)."""

import frappe
from frappe.utils import cint, flt, getdate

from installations.installations.api.geocoding import parse_geolocation_value
from installations.installations.api.invoice import _customer_phone_and_address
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
			"service_item",
			"service_item_name",
			"scheduled_date",
		],
		order_by="scheduled_date desc",
		limit_page_length=200,
	)


def _resolve_work_order_coords(doc):
	"""Coordinates for a Work Order: its own Location (Geolocation)
	field. Returns (lat, lng) or None. This is the map's definition
	of "located" — shared by _work_orders_for_map and
	get_unlocated_work_order_count so the two always partition the
	visible Work Orders exactly. (There is no Service Area fallback
	any more — Osama, 2026-11-27: Service Areas were deleted.)
	"""
	try:
		return parse_geolocation_value(getattr(doc, "location", None))
	except Exception:
		return None


def _work_orders_for_map(statuses, from_date=None, to_date=None):
	"""Core for the schedule-map work order endpoint.

	Returns Installation Work Orders whose status is in `statuses` (and
	whose scheduled_date falls in the optional from/to range) that resolve
	to map coordinates. Location is resolved from the work order's own
	Location (Geolocation) field. Only work orders that resolve to
	coordinates are returned.
	"""
	orders = _candidate_orders(statuses, from_date, to_date)

	# Customer phone/address are looked up once per customer (several
	# work orders usually share one customer).
	contact_cache = {}

	result = []
	for order in orders:
		try:
			doc = frappe.get_doc("Installation Work Order", order.name)
		except Exception:
			continue

		coords = _resolve_work_order_coords(doc)
		if not coords:
			continue

		lat, lng = coords
		if order.customer not in contact_cache:
			phone, address_text, _loc = _customer_phone_and_address(order.customer)
			contact_cache[order.customer] = (phone, address_text)
		phone, address_text = contact_cache[order.customer]
		# Number of AC units to install (same count as the Work Order
		# banner's "Planned installations": bundles by their components,
		# else the service item, else 1 for an external job; override
		# wins when set).
		bundle_items = {row.bundle_item for row in (doc.bundle_components or [])}
		installation_count = doc.installation_count_override or sum(
			flt(row.qty) for row in (doc.sales_items or []) if row.item_code in bundle_items
		)
		if not installation_count:
			installation_count = sum(
				flt(row.qty)
				for row in (doc.sales_items or [])
				if doc.service_item and row.item_code == doc.service_item
			)
		if not installation_count and doc.installation_job_type == "External Installation":
			installation_count = 1
		result.append(
			{
				"name": order.name,
				"customer": order.customer,
				"phone": phone,
				"address": address_text,
				"installation_count": installation_count or 0,
				"status": order.status,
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
	"""Work Orders in the range that do NOT appear on the map.

	A Work Order counts as located when it resolves to coordinates
	(its own Location field — the same resolution the map uses, via
	_resolve_work_order_coords). So this count + the map's order count
	always add up to the total visible Work Orders in the range.
	Returns {"count": n, "names": [work order names]} so the chip can
	link to exactly those orders in the native list. Same date range,
	statuses and scoping as get_work_orders_for_map. When neither box
	is checked, returns {"count": 0, "names": []}.
	"""
	statuses = []
	if cint(include_open):
		statuses += OPEN_WORK_ORDER_STATUSES
	if cint(include_completed):
		statuses += COMPLETED_WORK_ORDER_STATUSES
	if not statuses:
		return {"count": 0, "names": []}
	names = []
	for order in _candidate_orders(statuses, from_date, to_date):
		try:
			doc = frappe.get_doc("Installation Work Order", order.name)
		except Exception:
			continue
		if not _resolve_work_order_coords(doc):
			names.append(order.name)
	return {"count": len(names), "names": names}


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


@frappe.whitelist()
def get_report_suggestions(company=None):
    """Suggested sentences for the technician's work report.

    Read from the Company table the administrator maintains. A legacy
    Installation Settings table is read only when the Company table is
    empty, so an existing site keeps working until its settings screen
    is retired.
    """
    from installations.installations.setup import config

    company = company or config.default_company()
    suggestions = []
    if company and frappe.get_meta("Company").has_field(config.REPORT_SUGGESTIONS_FIELD):
        suggestions = frappe.get_all(
            "Installation Report Suggestion",
            filters={
                "parent": company,
                "parenttype": "Company",
                "parentfield": config.REPORT_SUGGESTIONS_FIELD,
            },
            pluck="sentence",
            order_by="idx",
        )
    if not suggestions and frappe.db.exists("DocType", "Installation Settings"):
        settings = frappe.get_single("Installation Settings")
        suggestions = [row.sentence for row in (settings.report_suggestions or []) if row.sentence]
    return {"suggestions": [sentence for sentence in suggestions if sentence]}
