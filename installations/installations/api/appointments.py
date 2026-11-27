"""Installation Appointments: the schedule reads appointments, not Work Orders.

One Work Order can have several appointments; each appointment carries its
own start/end datetime and its own technician/driver/assistant, so the
Calendar, Grid and Team Timeline views are driven by appointments. The
Map view still reads Work Orders (see get_work_orders_for_map) and is
untouched by this module.

Row-level scoping is the same as Work Orders: managers see everything,
team members and area responsibles see only their Work Orders' appointments
(see get_allowed_work_order_names in schedule_access).
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, get_datetime, getdate


def _time_str(value):
	"""A Time field value (time, timedelta or string) as "HH:MM:SS"."""
	if value is None:
		return None
	if hasattr(value, "strftime"):
		return value.strftime("%H:%M:%S")
	if hasattr(value, "total_seconds"):
		seconds = int(value.total_seconds())
		return f"{seconds // 3600:02d}:{(seconds % 3600) // 60:02d}:{seconds % 60:02d}"
	text = str(value).strip()
	parts = text.split(":")
	if len(parts) == 2:
		return text + ":00"
	return text


@frappe.whitelist()
def get_appointments(from_date, to_date):
	"""Appointments whose start falls in [from_date, to_date], in the shape
	the schedule page expects (one row per appointment).

	Fields: name (appointment), work_order, customer, scheduled_date,
	scheduled_start_time, scheduled_end_time, status (Work Order status),
	appointment_status, team [{id, name, role}].
	"""
	from installations.installations.api.schedule_access import (
		get_allowed_work_order_names,
	)

	start = getdate(from_date) if from_date else None
	end = getdate(to_date) if to_date else None
	if not start or not end or start > end:
		frappe.throw(_("Select a calendar date range."))
	allowed = get_allowed_work_order_names()
	if allowed == []:
		return []
	filters = {
		"starts_on": ["between", [f"{start} 00:00:00", f"{add_days(end, 1)} 00:00:00"]],
		"status": ["!=", "Cancelled"],
	}
	if allowed is not None:
		filters["work_order"] = ["in", allowed]
	rows = frappe.get_all(
		"Installation Appointment",
		filters=filters,
		fields=["name", "work_order", "starts_on", "ends_on", "status", "technician", "driver", "assistant"],
		order_by="starts_on asc, name asc",
	)
	if not rows:
		return []
	orders = {
		row.name: row
		for row in frappe.get_all(
			"Installation Work Order",
			filters={"name": ["in", list({row.work_order for row in rows})]},
			fields=["name", "customer", "status"],
		)
	}
	member_ids = {
		member
		for row in rows
		for member in (row.technician, row.driver, row.assistant)
		if member
	}
	member_names = {
		row.name: row.member_name
		for row in frappe.get_all(
			"Installation Team Member",
			filters={"name": ["in", sorted(member_ids)]} if member_ids else {"name": ["=", ""]},
			fields=["name", "member_name"],
		)
	}
	out = []
	for row in rows:
		order = orders.get(row.work_order)
		if not order or order.status == "Cancelled":
			continue
		starts_on = get_datetime(row.starts_on)
		ends_on = get_datetime(row.ends_on)
		team = []
		for field, role in (
			("technician", "Technician"),
			("driver", "Driver"),
			("assistant", "Assistant"),
		):
			member = row.get(field)
			if member:
				team.append({"id": member, "name": member_names.get(member) or member, "role": role})
		out.append(
			{
				"name": row.name,
				"work_order": row.work_order,
				"customer": order.customer,
				"scheduled_date": str(starts_on.date()),
				"scheduled_start_time": starts_on.strftime("%H:%M"),
				"scheduled_end_time": ends_on.strftime("%H:%M"),
				"status": order.status,
				"appointment_status": row.status,
				"team": team,
			}
		)
	return out


def find_conflicts(exclude, starts_on, ends_on, technician, driver, assistant):
	"""Other (non-cancelled) appointments overlapping [starts_on, ends_on)
	for any of the given team members.

	Returns [{appointment, work_order, starts_on, ends_on,
	members: [{member, member_name, role}]}].
	"""
	members = [member for member in (technician, driver, assistant) if member]
	if not members:
		return []
	others = frappe.get_all(
		"Installation Appointment",
		filters={
			"name": ["!=", exclude],
			"status": ["!=", "Cancelled"],
			"starts_on": ["<", ends_on],
			"ends_on": [">", starts_on],
		},
		fields=["name", "work_order", "starts_on", "ends_on", "technician", "driver", "assistant"],
	)
	if not others:
		return []
	member_ids = {
		member
		for row in others
		for member in (row.technician, row.driver, row.assistant)
		if member
	}
	member_names = {
		row.name: row.member_name
		for row in frappe.get_all(
			"Installation Team Member",
			filters={"name": ["in", sorted(member_ids)]} if member_ids else {"name": ["=", ""]},
			fields=["name", "member_name"],
		)
	}
	conflicts = []
	for row in others:
		clash = []
		for field, role in (
			("technician", "Technician"),
			("driver", "Driver"),
			("assistant", "Assistant"),
		):
			member = row.get(field)
			if member and member in members:
				clash.append(
					{"member": member, "member_name": member_names.get(member) or member, "role": role}
				)
		if clash:
			conflicts.append(
				{
					"appointment": row.name,
					"work_order": row.work_order,
					"starts_on": str(get_datetime(row.starts_on)),
					"ends_on": str(get_datetime(row.ends_on)),
					"members": clash,
				}
			)
	return conflicts


@frappe.whitelist()
def update_appointment_schedule(
	appointment, starts_on, ends_on, technician=None, driver=None, assistant=None, allow_conflict=0
):
	"""Move (or reassign) an appointment. Managers only.

	When the new time overlaps another appointment of the same team member
	and allow_conflict is not set, nothing is saved and the conflicts are
	returned so the caller can warn and ask for confirmation first.
	"""
	from installations.installations.api.schedule_access import _is_manager

	if not _is_manager(frappe.session.user):
		frappe.throw(_("Only an Installation Manager can reschedule appointments."))
	doc = frappe.get_doc("Installation Appointment", appointment)
	new_start = get_datetime(starts_on)
	new_end = get_datetime(ends_on)
	if not new_start or not new_end or new_end <= new_start:
		frappe.throw(_("End must be after Start."))
	tech = technician if technician is not None else doc.technician
	drv = driver if driver is not None else doc.driver
	asst = assistant if assistant is not None else doc.assistant
	conflicts = find_conflicts(doc.name, new_start, new_end, tech, drv, asst)
	if conflicts and not cint(allow_conflict):
		return {"ok": False, "conflicts": conflicts}
	doc.starts_on = new_start
	doc.ends_on = new_end
	doc.technician = tech
	doc.driver = drv
	doc.assistant = asst
	doc.save(ignore_permissions=True)
	# Keep the Work Order in step with the appointment it was dragged to:
	# the Map reads the Work Order's scheduled date, so if the appointment
	# moves and the Work Order does not, the Calendar and the Map disagree
	# about which day the job is on (WO-2026-00009 was scheduled 25 Nov
	# while its appointment sat on 21 Nov). set_value does not trigger
	# the Work Order's on_update, so the appointment is not moved back.
	frappe.db.set_value(
		"Installation Work Order",
		doc.work_order,
		{
			"scheduled_date": new_start.date(),
			"scheduled_start_time": new_start.strftime("%H:%M:%S"),
			"scheduled_end_time": new_end.strftime("%H:%M:%S"),
		},
	)
	return {"ok": True, "conflicts": conflicts}


def ensure_appointment_for_work_order(order):
	"""Create the Work Order's appointment if it has none, or move it to
	the Work Order's scheduled date/times when those changed in this save.

	Called from the Work Order's on_update, so a Work Order that is
	created (or given a scheduled date) always shows in the Calendar,
	Grid and Team Timeline, which read appointments, not Work Orders.
	Idempotent: a Work Order that already has an appointment whose date
	did not change is left alone, so an appointment the manager moved
	is never dragged back by a plain re-save. Scheduled Work Orders
	keep their scheduled date and times (an end time that is missing or
	not after the start becomes start + 1 hour). Unscheduled Work Orders
	get an appointment on their creation date, 09:00-10:00, so they show
	in their creation month and the manager can drag them to the real
	date. Returns the appointment name, or None when nothing was
	created or moved.
	"""
	from datetime import timedelta

	existing = frappe.get_all(
		"Installation Appointment",
		filters={"work_order": order.name, "status": ["!=", "Cancelled"]},
		fields=["name", "starts_on", "ends_on"],
		order_by="starts_on asc",
		limit=1,
	)
	if existing:
		# Move the appointment only when the Work Order's scheduled
		# date/times changed in THIS save (has_value_changed). A plain
		# re-save leaves it alone, so a manager's drag is never undone.
		if order.scheduled_date and (
			order.has_value_changed("scheduled_date")
			or order.has_value_changed("scheduled_start_time")
			or order.has_value_changed("scheduled_end_time")
		):
			start_time = _time_str(order.scheduled_start_time) or "09:00:00"
			start = get_datetime(f"{order.scheduled_date} {start_time}")
			end_time = _time_str(order.scheduled_end_time)
			end = (
				get_datetime(f"{order.scheduled_date} {end_time}")
				if end_time
				else start + timedelta(hours=1)
			)
			if end <= start:
				end = start + timedelta(hours=1)
			if get_datetime(existing[0].starts_on) != start or get_datetime(existing[0].ends_on) != end:
				frappe.db.set_value(
					"Installation Appointment",
					existing[0].name,
					{"starts_on": start, "ends_on": end},
				)
				return existing[0].name
		return None
	if order.scheduled_date:
		start_time = _time_str(order.scheduled_start_time) or "09:00:00"
		start = get_datetime(f"{order.scheduled_date} {start_time}")
		end_time = _time_str(order.scheduled_end_time)
		end = get_datetime(f"{order.scheduled_date} {end_time}") if end_time else start + timedelta(hours=1)
	else:
		day = getdate(order.creation)
		start = get_datetime(f"{day} 09:00:00")
		end = get_datetime(f"{day} 10:00:00")
	if end <= start:
		end = start + timedelta(hours=1)
	doc = frappe.new_doc("Installation Appointment")
	doc.work_order = order.name
	doc.customer = order.customer
	doc.starts_on = start
	doc.ends_on = end
	doc.status = "Scheduled"
	team = frappe.get_all(
		"Installation Work Order Team",
		filters={
			"parenttype": "Installation Work Order",
			"parentfield": "team",
			"parent": order.name,
		},
		fields=["technician", "driver", "assistant"],
		order_by="idx asc",
		limit=1,
	)
	if team:
		doc.technician = team[0].technician
		doc.driver = team[0].driver
		doc.assistant = team[0].assistant
	doc.insert(ignore_permissions=True)
	return doc.name


def backfill_appointments():
	"""Create one appointment for every Work Order that has none.

	Idempotent: Work Orders that already have an appointment are skipped.
	Scheduled Work Orders keep their scheduled date and times. Unscheduled
	Work Orders get an appointment on their creation date, 09:00-10:00, so
	they show in their creation month and the manager can drag them to the
	real date with drag-to-reschedule. Returns {"created": n, "skipped": m}.
	"""
	orders = frappe.get_all(
		"Installation Work Order",
		filters={"status": ["!=", "Cancelled"]},
		fields=["name", "customer", "scheduled_date", "scheduled_start_time", "scheduled_end_time", "creation"],
		order_by="scheduled_date asc, name asc",
	)
	created = 0
	for order in orders:
		if ensure_appointment_for_work_order(order):
			created += 1
	return {"created": created, "skipped": len(orders) - created}
