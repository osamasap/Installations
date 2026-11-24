import frappe


def execute(filters=None):
	from installations.installations.api.management_reports import require_manager

	require_manager()

	"""Work Order Report (Script Report).

	All filters are optional. The Desk UI only sends filters that have a
	value (get_filter_values drops falsy ones), so a Query Report's
	%(key)s placeholders raise KeyError when a filter is unset. Building
	the WHERE clause dynamically from the filters that are actually
	present avoids that entirely.
	"""
	filters = frappe._dict(filters or {})

	conditions = []
	params = {}

	if filters.get("status"):
		conditions.append("wo.status = %(status)s")
		params["status"] = filters.get("status")

	if filters.get("service_area"):
		conditions.append("wo.service_area = %(service_area)s")
		params["service_area"] = filters.get("service_area")

	if filters.get("team_member"):
		conditions.append(
			"""EXISTS (
				SELECT 1 FROM `tabInstallation Work Order Team` t2
				WHERE t2.parent = wo.name
					AND t2.parenttype = 'Installation Work Order'
					AND t2.parentfield = 'team'
					AND (t2.technician = %(team_member)s OR t2.driver = %(team_member)s OR t2.assistant = %(team_member)s)
			)"""
		)
		params["team_member"] = filters.get("team_member")

	if filters.get("from_date"):
		conditions.append("COALESCE(wo.scheduled_date, DATE(wo.creation)) >= %(from_date)s")
		params["from_date"] = filters.get("from_date")

	if filters.get("to_date"):
		conditions.append("COALESCE(wo.scheduled_date, DATE(wo.creation)) <= %(to_date)s")
		params["to_date"] = filters.get("to_date")

	where = " AND ".join(conditions) if conditions else "1 = 1"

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
		{"label": "Team Members", "fieldname": "team_members", "fieldtype": "Data", "width": 250},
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
			GROUP_CONCAT(CONCAT_WS(', ', t.technician_name, t.driver_name, t.assistant_name) SEPARATOR ', ') AS team_members
		FROM `tabInstallation Work Order` wo
		LEFT JOIN `tabInstallation Work Order Team` t
			ON t.parent = wo.name AND t.parenttype = 'Installation Work Order' AND t.parentfield = 'team'
		WHERE {where}
		GROUP BY wo.name, wo.customer, wo.service_item_name, wo.service_area, wo.scheduled_date, wo.status
		ORDER BY wo.scheduled_date DESC, wo.name DESC
		""".format(where=where),
		params,
		as_dict=True,
	)

	return columns, data
