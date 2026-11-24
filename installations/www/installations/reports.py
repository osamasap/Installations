import frappe
from installations.installations.api.locale import apply_locale
from installations.installations.api.management_reports import require_manager

no_cache = 1


def get_context(context):
    apply_locale(context)
    if frappe.session.user == "Guest":
        frappe.redirect("/login?redirect-to=/installations/reports")
    require_manager()
    context.show_job_profitability = "System Manager" in frappe.get_roles()
    return context
