import frappe


def execute(filters=None):
	from installations.installations.api.management_reports import require_manager

	require_manager()

	"""Installations by Technician (Script Report).

	team_member is mandatory (the UI forces a value); from_date/to_date
	are optional and the Desk UI does not send them when unset, so the
	date conditions are added only when the filter is present.
	"""
	filters = frappe._dict(filters or {})

	conditions = ["(t.technician = %(team_member)s OR t.driver = %(team_member)s OR t.assistant = %(team_member)s)"]
	params = {"team_member": filters.get("team_member")}

	if filters.get("from_date"):
		conditions.append("COALESCE(wo.scheduled_date, DATE(wo.creation)) >= %(from_date)s")
		params["from_date"] = filters.get("from_date")

	if filters.get("to_date"):
		conditions.append("COALESCE(wo.scheduled_date, DATE(wo.creation)) <= %(to_date)s")
		params["to_date"] = filters.get("to_date")

	where = " AND ".join(conditions)

	columns = [
		{
			"label": "Work Order",
			"fieldname": "work_order",
			"fieldtype": "Link",
			"options": "Installation Work Order",
			"width": 150,
		},
		{
			"label": "Customer",
			"fieldname": "customer",
			"fieldtype": "Link",
			"options": "Customer",
			"width": 180,
		},
		{"label": "Service Item", "fieldname": "service_item", "fieldtype": "Data", "width": 200},
		{
			"label": "Service Area",
			"fieldname": "service_area",
			"fieldtype": "Link",
			"options": "Installation Service Area",
			"width": 180,
		},
		{"label": "Scheduled Date", "fieldname": "scheduled_date", "fieldtype": "Date", "width": 120},
		{"label": "Status", "fieldname": "status", "fieldtype": "Data", "width": 130},
		{"label": "Role", "fieldname": "role", "fieldtype": "Data", "width": 120},
	]

	data = frappe.db.sql(
		"""
		SELECT
			wo.name AS work_order,
			wo.customer AS customer,
			wo.service_item_name AS service_item,
			wo.service_area AS service_area,
			wo.scheduled_date AS scheduled_date,
			wo.status AS status,
			CASE WHEN t.technician = %(team_member)s THEN 'Technician' WHEN t.driver = %(team_member)s THEN 'Driver' ELSE 'Assistant' END AS role
		FROM `tabInstallation Work Order` wo
		INNER JOIN `tabInstallation Work Order Team` t
			ON t.parent = wo.name AND t.parenttype = 'Installation Work Order' AND t.parentfield = 'team'
		WHERE {where}
		ORDER BY wo.scheduled_date DESC, wo.name DESC
		""".format(where=where),
		params,
		as_dict=True,
	)

	return columns, data
