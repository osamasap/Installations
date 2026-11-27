import frappe
from installations.installations.api.locale import apply_locale
from installations.installations.api.mobile_nav import mobile_nav_html

no_cache = 1


def get_context(context):
    apply_locale(context)
    if frappe.session.user == "Guest":
        frappe.redirect("/login?redirect-to=/installations/workflow")
    if not frappe.has_permission("Installation Work Order", "read"):
        frappe.throw(frappe._("You do not have access to the installations module."), frappe.PermissionError)
    context.mobile_nav = mobile_nav_html("workflow")
    return context
