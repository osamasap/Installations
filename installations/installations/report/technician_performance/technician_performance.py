import frappe
from frappe import _


def execute(filters=None):
	"""Technician Performance (Script Report).

	from_date/to_date are optional and the Desk UI does not send them
	when unset, so the date conditions are added only when present.
	"""
	from installations.installations.api.management_reports import require_manager

	require_manager()
	filters = frappe._dict(filters or {})

	conditions = []
	params = {}

	if filters.get("from_date"):
		conditions.append("COALESCE(wo.scheduled_date, DATE(wo.creation)) >= %(from_date)s")
		params["from_date"] = filters.get("from_date")

	if filters.get("to_date"):
		conditions.append("COALESCE(wo.scheduled_date, DATE(wo.creation)) <= %(to_date)s")
		params["to_date"] = filters.get("to_date")

	date_filter = " AND " + " AND ".join(conditions) if conditions else ""

	columns = [
		{"label": "Team Member", "fieldname": "team_member", "fieldtype": "Data", "width": 200},
		{"label": "Role", "fieldname": "role", "fieldtype": "Data", "width": 120},
		{"label": "Assigned", "fieldname": "assigned", "fieldtype": "Int", "width": 100},
		{"label": "Completed", "fieldname": "completed", "fieldtype": "Int", "width": 100},
		{"label": "Still Open", "fieldname": "still_open", "fieldtype": "Int", "width": 100},
	]

	data = frappe.db.sql(
		"""
		SELECT
			tm.name AS member_id,
			tm.member_name AS team_member,
			tm.role AS role,
			COUNT(DISTINCT wo.name) AS assigned,
			SUM(CASE WHEN wo.status IN ('Closed', 'Done - Pending Approval') THEN 1 ELSE 0 END) AS completed,
			SUM(CASE WHEN wo.status IN ('Open', 'Assigned', 'In Progress') THEN 1 ELSE 0 END) AS still_open
		FROM `tabInstallation Team Member` tm
		LEFT JOIN `tabInstallation Work Order Team` t
			ON (t.technician = tm.name OR t.driver = tm.name OR t.assistant = tm.name)
		LEFT JOIN `tabInstallation Work Order` wo
			ON wo.name = t.parent AND t.parenttype = 'Installation Work Order' AND t.parentfield = 'team'
			{date_filter}
		GROUP BY tm.name, tm.member_name, tm.role
		ORDER BY COUNT(DISTINCT wo.name) DESC, tm.member_name
		""".format(date_filter=date_filter),
		params,
		as_dict=True,
	)

	columns.append({"label": "Approved Devices", "fieldname": "approved_devices", "fieldtype": "Int", "width": 130})
	# Closed devices, folded in from the former "Installation Closed
	# Devices" report: approved quantities on Closed work orders only.
	columns.append({"label": "Closed Devices", "fieldname": "closed_devices", "fieldtype": "Int", "width": 130})
	quantities = frappe.db.sql(
		"""
		SELECT member.name AS member_id, member.member_name, qty.role,
		       SUM(qty.qty) AS devices, SUM(qty.qty * qty.commission_rate) AS commission
		FROM `tabInstallation Execution Quantity` qty
		JOIN `tabInstallation Work Order` wo ON wo.name = qty.parent
		JOIN `tabInstallation Team Member` member ON member.name = qty.team_member
		WHERE qty.parenttype = 'Installation Work Order' AND wo.work_approved = 1
		    AND wo.status != 'Cancelled'
		    AND wo.execution_date BETWEEN %(start)s AND %(end)s
		GROUP BY member.name, member.member_name, qty.role
		""",
		{"start": filters.get("from_date") or "1900-01-01", "end": filters.get("to_date") or "9999-12-31"},
		as_dict=True,
	)
	manager = bool({"System Manager", "Installation Manager"}.intersection(frappe.get_roles()))
	if manager:
		columns.append({"label": "Commission", "fieldname": "commission", "fieldtype": "Currency", "width": 125})
	lookup = {(row.member_id, row.role): row for row in data}
	for execution in quantities:
		key = (execution.member_id, execution.role)
		if key not in lookup:
			row = frappe._dict(member_id=execution.member_id, team_member=execution.member_name,
			                  role=execution.role, assigned=0, completed=0, still_open=0)
			lookup[key] = row
			data.append(row)
		lookup[key].approved_devices = int(execution.devices)
		if manager:
			lookup[key].commission = execution.commission
	for row in data:
		row.setdefault("approved_devices", 0)
		row.setdefault("closed_devices", 0)
	from installations.installations.api.management_reports import ROLES, performance

	closed_rows = performance(filters.get("from_date"), filters.get("to_date"), closed_only=True)
	closed_totals = {role: 0 for role in ROLES}
	for row in closed_rows:
		closed_totals[row.role] = closed_totals.get(row.role, 0) + int(row.qty)
		key = (row.team_member, row.role)
		if key in lookup:
			lookup[key].closed_devices = int(lookup[key].get("closed_devices") or 0) + int(row.qty)
		else:
			lookup[key] = frappe._dict(member_id=row.team_member, team_member=row.member_name,
				role=row.role, assigned=0, completed=0, still_open=0,
				approved_devices=0, closed_devices=int(row.qty))
			data.append(lookup[key])
	message = _("Devices in closed orders — Technician: {0}, Driver: {1}, Assistant: {2}.").format(
		closed_totals.get("Technician", 0), closed_totals.get("Driver", 0),
		closed_totals.get("Assistant", 0))
	chart = {"type": "bar", "data": {
		"labels": [row.team_member for row in data],
		"datasets": [{"name": role, "values": [
			row.approved_devices if row.role == role else 0 for row in data
		]} for role in ("Technician", "Driver", "Assistant")],
	}}
	return columns, data, message, chart
