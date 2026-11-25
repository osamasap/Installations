import frappe
from frappe import _
from frappe.utils import flt


TRANSPORT_CATEGORIES = ("Fuel", "Vehicle Maintenance", "Vehicle Spare Parts", "External Transport")


def execute(filters=None):
    from installations.installations.api.management_reports import require_treasury

    require_treasury()

    """Revenues and Expenses (Script Report).

    Per work order: revenue (settled Field Receipts — a submitted
    receipt with a submitted Payment Entry), parts cost (posted Stock
    Entry consumption), labor cost (submitted Timesheet costing), crew
    compensation (approved execution quantities), transport and other
    expenses (paid Installation Expense Requests, split by category),
    total expenses and net (revenue - expenses). The From/To dates
    apply to the receipt date for revenue, the request date for
    expenses, the execution date for compensation, the Stock Entry
    posting date for parts and the Timesheet detail date for labor.
    Parts and labor are work-order totals and cannot be split by
    collector. Payroll reconciliation, unlinked expenses and overhead
    are excluded.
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

    # Parts: posted Stock Entry consumption cost per work order
    # (same source as Installation Job Profitability).
    cond, params = date_conditions("se.posting_date")
    cond += [
        "se.docstatus = 1",
        "se.custom_installation_movement = 'Consumption'",
        "gl.is_cancelled = 0",
        "acc.root_type = 'Expense'",
    ]
    if work_order:
        cond.append("se.custom_installation_work_order = %(work_order)s")
        params["work_order"] = work_order
    parts = {
        row.work_order: flt(row.amount)
        for row in frappe.db.sql(
            """
            SELECT se.custom_installation_work_order AS work_order,
                SUM(gl.debit - gl.credit) AS amount
            FROM `tabStock Entry` se
            JOIN `tabGL Entry` gl ON gl.voucher_no = se.name AND gl.voucher_type = 'Stock Entry'
            JOIN `tabAccount` acc ON acc.name = gl.account
            WHERE {where}
            GROUP BY se.custom_installation_work_order
            """.format(where=" AND ".join(cond)),
            params,
            as_dict=True,
        )
        if row.work_order
    }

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

    # Paid expense requests per work order, split by category.
    def paid_expenses(categories):
        cond, params = date_conditions("er.request_date")
        cond += ["er.status = 'Paid'", "je.docstatus = 1", "er.work_order IS NOT NULL"]
        cond.append("er.category IN %(categories)s")
        params["categories"] = categories
        if collector:
            cond.append("er.team_member = %(collector)s")
            params["collector"] = collector
        if work_order:
            cond.append("er.work_order = %(work_order)s")
            params["work_order"] = work_order
        return {
            row.work_order: flt(row.amount)
            for row in frappe.db.sql(
                """
                SELECT er.work_order AS work_order, SUM(er.amount) AS amount
                FROM `tabInstallation Expense Request` er
                JOIN `tabJournal Entry` je ON je.name = er.journal_entry
                WHERE {where}
                GROUP BY er.work_order
                """.format(where=" AND ".join(cond)),
                params,
                as_dict=True,
            )
        }

    transport = paid_expenses(TRANSPORT_CATEGORIES)
    other = paid_expenses(("Handling", "Other"))

    # Work orders to show: with a collector filter, only orders with
    # revenue, compensation or expenses from that collector (parts and
    # labor cannot be split by collector); without one, any order with
    # revenue or any expense.
    orders = set(revenue) | set(compensation) | set(transport) | set(other)
    if not collector:
        orders |= set(parts) | set(labor)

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
        {"label": _("Parts Cost"), "fieldname": "parts", "fieldtype": "Currency", "width": 130},
        {"label": _("Labor Cost"), "fieldname": "labor", "fieldtype": "Currency", "width": 130},
        {"label": _("Crew Compensation"), "fieldname": "compensation", "fieldtype": "Currency", "width": 140},
        {"label": _("Transport Expenses"), "fieldname": "transport", "fieldtype": "Currency", "width": 140},
        {"label": _("Other Expenses"), "fieldname": "other", "fieldtype": "Currency", "width": 130},
        {"label": _("Total Expenses"), "fieldname": "total_expenses", "fieldtype": "Currency", "width": 140},
        {"label": _("Net"), "fieldname": "net", "fieldtype": "Currency", "width": 130},
    ]

    data = []
    for name in sorted(orders):
        total_expenses = (
            flt(parts.get(name))
            + flt(labor.get(name))
            + flt(compensation.get(name))
            + flt(transport.get(name))
            + flt(other.get(name))
        )
        data.append(
            {
                "work_order": name,
                "customer": customers.get(name),
                "collectors": ", ".join(sorted(set(revenue_collectors.get(name, [])))),
                "revenue": flt(revenue.get(name)),
                "parts": flt(parts.get(name)),
                "labor": flt(labor.get(name)),
                "compensation": flt(compensation.get(name)),
                "transport": flt(transport.get(name)),
                "other": flt(other.get(name)),
                "total_expenses": flt(total_expenses, 2),
                "net": flt(flt(revenue.get(name)) - total_expenses, 2),
            }
        )

    message = _(
        "Dates apply to the receipt date for revenue, the request date for expenses, "
        "the execution date for compensation, the Stock Entry posting date for parts "
        "and the Timesheet detail date for labor. Parts and labor are work-order totals "
        "and cannot be split by collector. Payroll reconciliation, unlinked expenses "
        "and overhead are excluded."
    )
    return columns, data, message
