import frappe
from installations.installations.api.locale import apply_locale
from installations.installations.api.mobile_nav import mobile_nav_html


no_cache = 1


def get_context(context):
	apply_locale(context)
	# The "My Work Orders" page is for logged-in users only: a guest
	# is sent to login.
	if frappe.session.user == "Guest":
		frappe.redirect("/login?redirect-to=/installations/my-work-orders")

	context.csrf_token = frappe.local.session.data.csrf_token
	context.mobile_nav = mobile_nav_html("my-work-orders")
	return context
