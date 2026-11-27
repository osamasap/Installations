import frappe
from installations.installations.api.locale import apply_locale
from installations.installations.api.mobile_nav import mobile_nav_html
from installations.installations.api.schedule_access import _is_manager


no_cache = 1


def get_context(context):
	apply_locale(context)
	# The installations schedule page is for logged-in users only: a guest
	# is sent to login.
	if frappe.session.user == "Guest":
		frappe.redirect("/login?redirect-to=/installations/schedule")

	context.title = "Installation Schedule"
	context.is_manager = _is_manager(frappe.session.user)
	context.csrf_token = frappe.sessions.get_csrf_token()
	context.mobile_nav = mobile_nav_html("schedule")
	return context
