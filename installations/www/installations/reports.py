import frappe
from frappe import _
from urllib.parse import quote

from installations.installations.api.locale import apply_locale
from installations.installations.api.management_reports import REPORT_GROUPS, TREASURY_REPORTS


FINANCE_ROLES = {"Accounts User", "Accounts Manager", "System Manager"}


def _finance(user=None):
    return bool(FINANCE_ROLES.intersection(frappe.get_roles(user or frappe.session.user)))
from installations.installations.api.schedule_access import _is_manager

no_cache = 1


def get_context(context):
    apply_locale(context)
    if frappe.session.user == "Guest":
        frappe.redirect("/login?redirect-to=/installations/reports")
    # Per-report gate (not a blanket allow): managers see every report;
    # Accounts roles see only the treasury reports. Anyone else sees
    # nothing. Each Script Report enforces the same gate again in its
    # own execute(), so this page only decides what is listed.
    is_manager = _is_manager(frappe.session.user)
    if not is_manager and not _finance():
        frappe.throw(
            _("Only installation managers or Accounts can view these reports."),
            frappe.PermissionError,
        )
    show_job_profitability = "System Manager" in frappe.get_roles()
    context.show_job_profitability = show_job_profitability
    groups = []
    for title, reports in REPORT_GROUPS:
        items = []
        for name, description in reports:
            if name == "Installation Job Profitability" and not show_job_profitability:
                continue
            if name not in TREASURY_REPORTS and not is_manager:
                continue
            items.append(
                {
                    "name": name,
                    "url": "/app/query-report/" + quote(name),
                    "description": description,
                }
            )
        if items:
            groups.append({"title": title, "reports": items})
    context.report_groups = groups
    return context
