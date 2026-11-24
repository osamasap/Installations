import frappe


def execute(filters=None):
	from installations.installations.api.management_reports import require_manager

	require_manager()

	"""Installations by Status (Script Report).

	from_date/to_date are optional and the Desk UI does not send them
	when unset, so the date conditions are added only when present.
	"""
	filters = frappe._dict(filters or {})

	conditions = []
	params = {}

	if filters.get("from_date"):
		conditions.append("COALESCE(wo.scheduled_date, DATE(wo.creation)) >= %(from_date)s")
		params["from_date"] = filters.get("from_date")

	if filters.get("to_date"):
		conditions.append("COALESCE(wo.scheduled_date, DATE(wo.creation)) <= %(to_date)s")
		params["to_date"] = filters.get("to_date")

	where = " AND ".join(conditions) if conditions else "1 = 1"

	columns = [
		{"label": "Status", "fieldname": "status", "fieldtype": "Data", "width": 200},
		{"label": "Work Orders", "fieldname": "work_orders", "fieldtype": "Int", "width": 120},
	]

	data = frappe.db.sql(
		"""
		SELECT
			wo.status AS status,
			COUNT(*) AS work_orders
		FROM `tabInstallation Work Order` wo
		WHERE {where}
		GROUP BY wo.status
		ORDER BY COUNT(*) DESC
		""".format(where=where),
		params,
		as_dict=True,
	)

	return columns, data
