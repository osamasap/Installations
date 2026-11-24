from frappe import _

from installations.installations.api.management_reports import ROLES, performance, require_manager


def execute(filters=None):
    require_manager()
    filters = filters or {}
    rows = performance(filters.get("from_date"), filters.get("to_date"), closed_only=True)
    totals = {role: sum(row.qty for row in rows if row.role == role) for role in ROLES}
    columns = [
        {"label": _("Role"), "fieldname": "role", "fieldtype": "Data", "width": 150},
        {"label": _("Devices in Closed Orders"), "fieldname": "devices", "fieldtype": "Int", "width": 220},
    ]
    chart = {"type": "bar", "data": {"labels": [_(role) for role in ROLES],
        "datasets": [{"name": _("Devices"), "values": [totals[role] for role in ROLES]}]}}
    return columns, [{"role": _(role), "devices": totals[role]} for role in ROLES], None, chart
