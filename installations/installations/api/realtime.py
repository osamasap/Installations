import frappe


def publish_work_order_changed(doc, method=None):
	"""Notify open Schedule/List screens to refresh silently.

	Broadcast with only the work order name/status; each screen
	refetches through its own permission-checked API, so no data
	leaks to users who cannot see the order.
	"""
	frappe.publish_realtime(
		"installations_work_order_changed",
		{"name": doc.name, "status": doc.get("status"), "scheduled_date": str(doc.get("scheduled_date") or "")},
		after_commit=True,
	)
