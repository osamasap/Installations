import frappe
from frappe import _
from urllib.parse import quote

from installations.installations.api.locale import apply_locale
from installations.installations.api.schedule_access import _is_manager

no_cache = 1

# Treasury reports (cash): installation managers AND Accounts roles.
# Every other report on this page is manager-only.
TREASURY_REPORTS = {"Account Settlement", "Treasury Movement", "Revenues and Expenses"}

# Script Report directory: (category, ((report name, description), ...)).
# Descriptions are English source strings; Arabic comes from ar.csv.
REPORT_GROUPS = (
    (
        "Work Orders",
        (
            ("Work Order Report", "All work orders with status, area, team and dates."),
            ("Installations by Status", "Count of work orders by status."),
        ),
    ),
    (
        "Technicians",
        (
            ("Installations by Technician", "Work orders assigned to one team member."),
            (
                "Technician Performance",
                "Assigned, completed and open work per team member, with approved devices, closed devices and commission.",
            ),
        ),
    ),
    (
        "Treasury & Cash",
        (
            (
                "Account Settlement",
                "Per collector: collected, settled into custody, deposited to main cash, outstanding and not yet deposited.",
            ),
            (
                "Treasury Movement",
                "Chronological cash movements in the custody and main cash accounts, with running balance.",
            ),
            (
                "Revenues and Expenses",
                "Collections vs expenses per work order and collector.",
            ),
        ),
    ),
    (
        "Profitability",
        (
            (
                "Installation Job Profitability",
                "Invoiced revenue vs recorded direct cost per work order.",
            ),
        ),
    ),
)


def get_context(context):
    apply_locale(context)
    if frappe.session.user == "Guest":
        frappe.redirect("/login?redirect-to=/installations/reports")
    # Per-report gate (not a blanket allow): managers see every report;
    # Accounts roles see only the treasury reports. Anyone else sees
    # nothing. Each Script Report enforces the same gate again in its
    # own execute(), so this page only decides what is listed.
    from installations.installations.api.expense_requests import finance

    is_manager = _is_manager(frappe.session.user)
    if not is_manager and not finance():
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
