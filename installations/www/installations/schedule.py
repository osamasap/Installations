import frappe
from installations.installations.api.locale import apply_locale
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
	# No top nav bar on this page (Osama, 2026-11-30): the
	# "Installations" title + hamburger menu wasted vertical space
	# above the map/schedule. Navigation stays available from the
	# Desk sidebar (the installation-schedule Desk page embeds this
	# page) and from the other www pages, which keep their nav bar.
	context.mobile_nav = ""
	return context
