import frappe


def execute(filters=None):
	from installations.installations.api.management_reports import require_manager

	require_manager()

	"""Collector Outstanding (Script Report).

	Per collector: how much cash they collected (Field Receipts), how
	much of it was settled (a submitted receipt with a submitted Payment
	Entry), and how much they still hold (collected - settled). The whole
	team shares one custody cash account, so this report — not a separate
	account per person — is how the manager sees who holds how much.
	"""
	filters = frappe._dict(filters or {})

	conditions = ["r.docstatus < 2"]
	params = {}

	if filters.get("work_order"):
		conditions.append("r.work_order = %(work_order)s")
		params["work_order"] = filters.get("work_order")

	if filters.get("collector"):
		conditions.append("r.collector = %(collector)s")
		params["collector"] = filters.get("collector")

	if filters.get("from_date"):
		conditions.append("r.receipt_date >= %(from_date)s")
		params["from_date"] = filters.get("from_date")

	if filters.get("to_date"):
		conditions.append("r.receipt_date <= %(to_date)s")
		params["to_date"] = filters.get("to_date")

	where = " AND ".join(conditions)

	columns = [
		{
			"label": "Collector",
			"fieldname": "collector",
			"fieldtype": "Link",
			"options": "Installation Team Member",
			"width": 160,
		},
		{"label": "Collector Name", "fieldname": "collector_name", "fieldtype": "Data", "width": 200},
		{"label": "Total Collected", "fieldname": "collected", "fieldtype": "Currency", "width": 140},
		{"label": "Total Settled", "fieldname": "settled", "fieldtype": "Currency", "width": 140},
		{"label": "Outstanding", "fieldname": "outstanding", "fieldtype": "Currency", "width": 140},
		{"label": "Receipts", "fieldname": "receipts", "fieldtype": "Int", "width": 90},
	]

	data = frappe.db.sql(
		"""
		SELECT
			r.collector AS collector,
			m.member_name AS collector_name,
			SUM(r.amount) AS collected,
			SUM(CASE WHEN r.docstatus = 1 AND pe.docstatus = 1 THEN r.amount ELSE 0 END) AS settled,
			SUM(CASE WHEN r.docstatus = 1 AND pe.docstatus = 1 THEN 0 ELSE r.amount END) AS outstanding,
			COUNT(r.name) AS receipts
		FROM `tabInstallation Field Receipt` r
		LEFT JOIN `tabInstallation Team Member` m ON m.name = r.collector
		LEFT JOIN `tabPayment Entry` pe ON pe.name = r.payment_entry
		WHERE {where}
		GROUP BY r.collector, m.member_name
		ORDER BY outstanding DESC, collected DESC
		""".format(where=where),
		params,
		as_dict=True,
	)

	return columns, data
