import frappe
from frappe import _
from frappe.utils import flt


def execute(filters=None):
    from installations.installations.api.management_reports import require_treasury

    require_treasury()

    """Account Settlement (Script Report).

    Per collector: total collected (Field Receipts), total settled into
    the custody cash account (a submitted receipt with a submitted
    Payment Entry posted to custody), total deposited to the main cash
    account (settled receipts whose treasury Journal Entry is
    submitted), outstanding (collected - settled) and not yet deposited
    (settled - deposited).
    """
    filters = frappe._dict(filters or {})

    conditions = ["r.docstatus < 2"]
    params = {}

    if filters.get("collector"):
        conditions.append("r.collector = %(collector)s")
        params["collector"] = filters.get("collector")

    if filters.get("from_date"):
        conditions.append("r.receipt_date >= %(from_date)s")
        params["from_date"] = filters.get("from_date")

    if filters.get("to_date"):
        conditions.append("r.receipt_date <= %(to_date)s")
        params["to_date"] = filters.get("to_date")

    where = " AND ".join(conditions)

    columns = [
        {
            "label": _("Collector"),
            "fieldname": "collector",
            "fieldtype": "Link",
            "options": "Installation Team Member",
            "width": 160,
        },
        {"label": _("Collector Name"), "fieldname": "collector_name", "fieldtype": "Data", "width": 200},
        {"label": _("Total Collected"), "fieldname": "collected", "fieldtype": "Currency", "width": 140},
        {"label": _("Total Settled"), "fieldname": "settled", "fieldtype": "Currency", "width": 140},
        {"label": _("Total Deposited"), "fieldname": "deposited", "fieldtype": "Currency", "width": 140},
        {"label": _("Outstanding"), "fieldname": "outstanding", "fieldtype": "Currency", "width": 140},
        {"label": _("Not Yet Deposited"), "fieldname": "not_deposited", "fieldtype": "Currency", "width": 150},
        {"label": _("Receipts"), "fieldname": "receipts", "fieldtype": "Int", "width": 90},
    ]

    data = frappe.db.sql(
        """
        SELECT
            r.collector AS collector,
            m.member_name AS collector_name,
            SUM(r.amount) AS collected,
            SUM(CASE WHEN r.docstatus = 1 AND pe.docstatus = 1 AND r.custody_cash_account IS NOT NULL THEN r.amount ELSE 0 END) AS settled,
            SUM(CASE WHEN r.docstatus = 1 AND pe.docstatus = 1 AND r.custody_cash_account IS NOT NULL AND je.docstatus = 1 THEN r.amount ELSE 0 END) AS deposited,
            SUM(CASE WHEN r.docstatus = 1 AND pe.docstatus = 1 AND r.custody_cash_account IS NOT NULL THEN 0 ELSE r.amount END) AS outstanding,
            SUM(CASE WHEN r.docstatus = 1 AND pe.docstatus = 1 AND r.custody_cash_account IS NOT NULL AND (je.name IS NULL OR je.docstatus != 1) THEN r.amount ELSE 0 END) AS not_deposited,
            COUNT(r.name) AS receipts
        FROM `tabInstallation Field Receipt` r
        LEFT JOIN `tabInstallation Team Member` m ON m.name = r.collector
        LEFT JOIN `tabPayment Entry` pe ON pe.name = r.payment_entry
        LEFT JOIN `tabJournal Entry` je ON je.name = r.treasury_entry
        WHERE {where}
        GROUP BY r.collector, m.member_name
        ORDER BY outstanding DESC, collected DESC
        """.format(where=where),
        params,
        as_dict=True,
    )

    return columns, data
