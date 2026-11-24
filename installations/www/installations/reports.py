import frappe
from urllib.parse import quote

from installations.installations.api.locale import apply_locale
from installations.installations.api.management_reports import require_manager

no_cache = 1

# Script Report directory: (category, ((report name, description), ...)).
# Descriptions are English source strings; Arabic comes from ar.csv.
REPORT_GROUPS = (
    (
        "Work Orders",
        (
            ("Work Order Report", "All work orders with status, area, team and dates."),
            ("Installations by Status", "Count of work orders by status."),
            (
                "Installation Closed Devices",
                "Devices completed in closed work orders, by role.",
            ),
        ),
    ),
    (
        "Technicians",
        (
            ("Installations by Technician", "Work orders assigned to one team member."),
            (
                "Technician Performance",
                "Assigned, completed and open work per team member, with approved devices and commission.",
            ),
        ),
    ),
    (
        "Treasury & Cash",
        (
            (
                "Collector Outstanding",
                "Cash each collector still holds: collected, settled and outstanding.",
            ),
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
    require_manager()
    show_job_profitability = "System Manager" in frappe.get_roles()
    context.show_job_profitability = show_job_profitability
    groups = []
    for title, reports in REPORT_GROUPS:
        items = []
        for name, description in reports:
            if name == "Installation Job Profitability" and not show_job_profitability:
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
