import frappe
from installations.installations.api.locale import apply_locale
from installations.installations.api.mobile_nav import mobile_nav_html

no_cache = 1


def get_context(context):
    apply_locale(context)
    if frappe.session.user == "Guest":
        frappe.redirect("/login?redirect-to=/installations/warehouse")
    context.csrf_token = frappe.sessions.get_csrf_token()
    context.mobile_nav = mobile_nav_html("warehouse")
    return context
