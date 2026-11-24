"""Dashboard overrides for doctypes owned by other apps.

`override_doctype_dashboards` (hooks.py) calls these with the base
dashboard data and expects the modified data back.
"""


def get_sales_invoice_dashboard_data(data):
	"""Show the Installation Work Orders created from a Sales Invoice
	on the invoice's Connections (dashboard).

	The Work Order's `sales_invoice` field is the standard link field,
	so the dashboard counts Work Orders where sales_invoice = this
	invoice - no non_standard_fieldnames entry is needed. One invoice
	can create several Work Orders (one per service item); all of them
	appear under the "Installations" group.
	"""
	data["transactions"] = data.get("transactions") or []
	data["transactions"].append(
		{"label": "Installations", "items": ["Installation Work Order"]}
	)
	return data
