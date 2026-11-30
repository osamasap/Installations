import frappe
from frappe import _
from frappe.utils import flt


def execute(filters=None):
    from installations.installations.api.management_reports import require_treasury

    require_treasury()

    """Revenues and Expenses (Script Report).

    Per work order: revenue (settled Field Receipts — a submitted
    receipt with a submitted Payment Entry), labor cost (submitted
    Timesheet costing), crew compensation (approved execution
    quantities), total expenses and net (revenue - expenses). The
    From/To dates apply to the receipt date for revenue, the execution
    date for compensation and the Timesheet detail date for labor.
    Labor is a work-order total and cannot be split by collector.
    Payroll reconciliation and overhead are excluded.
    """
    filters = frappe._dict(filters or {})
    collector = filters.get("collector")
    work_order = filters.get("work_order")
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")

    def date_conditions(field):
        cond, params = [], {}
        if from_date:
            cond.append("{0} >= %(from_date)s".format(field))
            params["from_date"] = from_date
        if to_date:
            cond.append("{0} <= %(to_date)s".format(field))
            params["to_date"] = to_date
        return cond, params

    # Revenue: settled receipts per work order.
    cond, params = date_conditions("r.receipt_date")
    cond += ["r.docstatus = 1", "pe.docstatus = 1"]
    if collector:
        cond.append("r.collector = %(collector)s")
        params["collector"] = collector
    if work_order:
        cond.append("r.work_order = %(work_order)s")
        params["work_order"] = work_order
    revenue = {
        row.work_order: flt(row.amount)
        for row in frappe.db.sql(
            """
            SELECT r.work_order AS work_order, SUM(r.amount) AS amount
            FROM `tabInstallation Field Receipt` r
            JOIN `tabPayment Entry` pe ON pe.name = r.payment_entry
            WHERE {where}
            GROUP BY r.work_order
            """.format(where=" AND ".join(cond)),
            params,
            as_dict=True,
        )
    }
    revenue_collectors = {}
    for row in frappe.db.sql(
        """
        SELECT r.work_order AS work_order, m.member_name AS name
        FROM `tabInstallation Field Receipt` r
        JOIN `tabPayment Entry` pe ON pe.name = r.payment_entry
        LEFT JOIN `tabInstallation Team Member` m ON m.name = r.collector
        WHERE {where}
        GROUP BY r.work_order, m.member_name
        """.format(where=" AND ".join(cond)),
        params,
        as_dict=True,
    ):
        revenue_collectors.setdefault(row.work_order, []).append(row.name or row.work_order)

    # Labor: submitted Timesheet costing per work order.
    cond, params = date_conditions("DATE(d.from_time)")
    cond += ["d.docstatus = 1", "d.custom_installation_work_order IS NOT NULL"]
    if work_order:
        cond.append("d.custom_installation_work_order = %(work_order)s")
        params["work_order"] = work_order
    labor = {
        row.work_order: flt(row.amount)
        for row in frappe.db.sql(
            """
            SELECT d.custom_installation_work_order AS work_order,
                SUM(d.base_costing_amount) AS amount
            FROM `tabTimesheet Detail` d
            WHERE {where}
            GROUP BY d.custom_installation_work_order
            """.format(where=" AND ".join(cond)),
            params,
            as_dict=True,
        )
        if row.work_order
    }

    # Crew compensation: approved execution quantities per work order.
    cond, params = date_conditions("wo.execution_date")
    cond += [
        "qty.parenttype = 'Installation Work Order'",
        "wo.work_approved = 1",
        "wo.status != 'Cancelled'",
    ]
    if collector:
        cond.append("qty.team_member = %(collector)s")
        params["collector"] = collector
    if work_order:
        cond.append("qty.parent = %(work_order)s")
        params["work_order"] = work_order
    compensation = {
        row.work_order: flt(row.amount)
        for row in frappe.db.sql(
            """
            SELECT qty.parent AS work_order,
                SUM(qty.qty * qty.commission_rate) AS amount
            FROM `tabInstallation Execution Quantity` qty
            JOIN `tabInstallation Work Order` wo ON wo.name = qty.parent
            WHERE {where}
            GROUP BY qty.parent
            """.format(where=" AND ".join(cond)),
            params,
            as_dict=True,
        )
    }

    # Work orders to show: with a collector filter, only orders with
    # revenue or compensation from that collector (labor
    # cannot be split by collector); without one, any order with
    # revenue, labor or compensation.
    orders = set(revenue) | set(compensation)
    if not collector:
        orders |= set(labor)

    customers = {
        row.name: row.customer
        for row in frappe.get_all(
            "Installation Work Order",
            filters={"name": ["in", sorted(orders)]} if orders else {"name": "___none___"},
            fields=["name", "customer"],
        )
    }

    columns = [
        {
            "label": _("Work Order"),
            "fieldname": "work_order",
            "fieldtype": "Link",
            "options": "Installation Work Order",
            "width": 150,
        },
        {
            "label": _("Customer"),
            "fieldname": "customer",
            "fieldtype": "Link",
            "options": "Customer",
            "width": 170,
        },
        {"label": _("Collectors"), "fieldname": "collectors", "fieldtype": "Data", "width": 180},
        {"label": _("Cash-Collected Revenue"), "fieldname": "revenue", "fieldtype": "Currency", "width": 130},
        {"label": _("Labor Cost"), "fieldname": "labor", "fieldtype": "Currency", "width": 130},
        {"label": _("Crew Compensation"), "fieldname": "compensation", "fieldtype": "Currency", "width": 140},
        {"label": _("Total Expenses"), "fieldname": "total_expenses", "fieldtype": "Currency", "width": 140},
        {"label": _("Net"), "fieldname": "net", "fieldtype": "Currency", "width": 130},
    ]

    data = []
    for name in sorted(orders):
        total_expenses = flt(labor.get(name)) + flt(compensation.get(name))
        data.append(
            {
                "work_order": name,
                "customer": customers.get(name),
                "collectors": ", ".join(sorted(set(revenue_collectors.get(name, [])))),
                "revenue": flt(revenue.get(name)),
                "labor": flt(labor.get(name)),
                "compensation": flt(compensation.get(name)),
                "total_expenses": flt(total_expenses, 2),
                "net": flt(flt(revenue.get(name)) - total_expenses, 2),
            }
        )

    message = _(
        "Dates apply to the receipt date for revenue, "
        "the execution date for compensation and the Timesheet detail date for labor. "
        "Labor is a work-order total and cannot be split by collector. Payroll "
        "reconciliation and overhead are excluded."
    )
    return columns, data, message
