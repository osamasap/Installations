import frappe
from frappe import _
from frappe.utils import flt, getdate


def execute(filters=None):
    from installations.installations.api.management_reports import require_treasury

    require_treasury()

    """Treasury Movement (Script Report).

    Chronological cash movements in the installation custody account
    and the main cash account: collections in (settled Field Receipts,
    dated by their Payment Entry), deposits (Contra Entry Journal
    Entries moving custody cash to main cash, one row out of custody
    and one row into main cash per receipt) and expense disbursements
    out (Cash Entry Journal Entries for approved Installation Expense
    Requests, credited from a treasury cash account). Each account
    carries its own running balance; the opening balance is the net of
    the same movements before the From date.
    """
    filters = frappe._dict(filters or {})

    account = filters.get("account")
    collector = filters.get("collector")
    work_order = filters.get("work_order")
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")

    rows = []

    # 1) Collections in: settled cash receipts (submitted receipt +
    # submitted Payment Entry posted to the custody account). The
    # movement date is the Payment Entry posting date.
    conditions = ["r.docstatus = 1", "r.custody_cash_account IS NOT NULL", "pe.docstatus = 1"]
    params = {}
    if account:
        conditions.append("r.custody_cash_account = %(account)s")
        params["account"] = account
    if collector:
        conditions.append("r.collector = %(collector)s")
        params["collector"] = collector
    if work_order:
        conditions.append("r.work_order = %(work_order)s")
        params["work_order"] = work_order
    for row in frappe.db.sql(
        """
        SELECT r.name AS reference, r.custody_cash_account AS account,
            pe.posting_date AS posting_date, r.amount AS amount,
            r.collector AS collector, r.work_order AS work_order
        FROM `tabInstallation Field Receipt` r
        JOIN `tabPayment Entry` pe ON pe.name = r.payment_entry
        WHERE {where}
        """.format(where=" AND ".join(conditions)),
        params,
        as_dict=True,
    ):
        rows.append(
            {
                "date": row.posting_date,
                "account": row.account,
                "kind": 0,
                "movement": _("Collection"),
                "reference": row.reference,
                "collector": row.collector,
                "work_order": row.work_order,
                "amount_in": flt(row.amount),
                "amount_out": 0,
            }
        )

    # 2) Deposits: submitted Contra Entry Journal Entries linked to
    # receipts. One row out of custody and one row into main cash per
    # receipt, both dated the Journal Entry posting date.
    je_conditions = ["je.docstatus = 1"]
    je_params = {}
    if collector:
        je_conditions.append("r.collector = %(collector)s")
        je_params["collector"] = collector
    if work_order:
        je_conditions.append("r.work_order = %(work_order)s")
        je_params["work_order"] = work_order
    deposits = frappe.db.sql(
        """
        SELECT je.name AS journal_entry, je.posting_date AS posting_date,
            r.name AS receipt, r.amount AS amount, r.collector AS collector,
            r.work_order AS work_order, r.custody_cash_account AS custody_account
        FROM `tabJournal Entry` je
        JOIN `tabInstallation Treasury Receipt` tr
            ON tr.parent = je.name AND tr.parenttype = 'Journal Entry'
            AND tr.parentfield = 'custom_installation_treasury_receipts'
        JOIN `tabInstallation Field Receipt` r ON r.name = tr.receipt
        WHERE {where}
        """.format(where=" AND ".join(je_conditions)),
        je_params,
        as_dict=True,
    )
    je_names = sorted({row.journal_entry for row in deposits})
    debit_account = {}
    if je_names:
        for parent, acc in frappe.db.sql(
            """
            SELECT parent, account FROM `tabJournal Entry Account`
            WHERE parent IN %(names)s AND parenttype = 'Journal Entry' AND debit > 0
            """,
            {"names": je_names},
            as_dict=False,
        ):
            debit_account[parent] = acc
    for row in deposits:
        main = debit_account.get(row.journal_entry)
        if row.custody_account and (not account or row.custody_account == account):
            rows.append(
                {
                    "date": row.posting_date,
                    "account": row.custody_account,
                    "kind": 1,
                    "movement": _("Deposit"),
                    "reference": row.journal_entry,
                    "collector": row.collector,
                    "work_order": row.work_order,
                    "amount_in": 0,
                    "amount_out": flt(row.amount),
                }
            )
        if main and (not account or main == account):
            rows.append(
                {
                    "date": row.posting_date,
                    "account": main,
                    "kind": 1,
                    "movement": _("Deposit"),
                    "reference": row.journal_entry,
                    "collector": row.collector,
                    "work_order": row.work_order,
                    "amount_in": flt(row.amount),
                    "amount_out": 0,
                }
            )

    # 3) Expense disbursements out: submitted Cash Entry Journal
    # Entries for approved expense requests, credited from a cash
    # account. Only the treasury accounts (custody / main cash) are
    # shown.
    dis_conditions = ["je.docstatus = 1"]
    dis_params = {}
    if collector:
        dis_conditions.append("er.team_member = %(collector)s")
        dis_params["collector"] = collector
    if work_order:
        dis_conditions.append("er.work_order = %(work_order)s")
        dis_params["work_order"] = work_order
    disbursements = frappe.db.sql(
        """
        SELECT je.name AS journal_entry, je.posting_date AS posting_date,
            er.name AS request, er.amount AS amount, er.team_member AS collector,
            er.work_order AS work_order
        FROM `tabJournal Entry` je
        JOIN `tabInstallation Expense Request` er ON er.name = je.custom_installation_expense_request
        WHERE {where}
        """.format(where=" AND ".join(dis_conditions)),
        dis_params,
        as_dict=True,
    )
    dis_names = sorted({row.journal_entry for row in disbursements})
    credit_account = {}
    if dis_names:
        for parent, acc in frappe.db.sql(
            """
            SELECT parent, account FROM `tabJournal Entry Account`
            WHERE parent IN %(names)s AND parenttype = 'Journal Entry' AND credit > 0
            """,
            {"names": dis_names},
            as_dict=False,
        ):
            credit_account[parent] = acc
    # Disbursements are paid from the main treasury cash account
    # only (the shared installation cash account 1111 is gone).
    treasury_accounts = {
        frappe.db.get_single_value("Installation Settings", "main_cash_account"),
    } - {None}
    for row in disbursements:
        cash = credit_account.get(row.journal_entry)
        if not cash or cash not in treasury_accounts:
            continue
        if account and cash != account:
            continue
        rows.append(
            {
                "date": row.posting_date,
                "account": cash,
                "kind": 2,
                "movement": _("Expense Disbursement"),
                "reference": row.journal_entry,
                "collector": row.collector,
                "work_order": row.work_order,
                "amount_in": 0,
                "amount_out": flt(row.amount),
            }
        )

    # Opening balance per account: net of the same movements before
    # the From date (same account/collector/work-order filters).
    opening = {}
    for row in rows:
        if from_date and getdate(row["date"]) < getdate(from_date):
            opening[row["account"]] = (
                flt(opening.get(row["account"]), 2) + flt(row["amount_in"]) - flt(row["amount_out"])
            )

    def in_period(row):
        if from_date and getdate(row["date"]) < getdate(from_date):
            return False
        if to_date and getdate(row["date"]) > getdate(to_date):
            return False
        return True

    period_rows = [row for row in rows if in_period(row)]
    period_rows.sort(key=lambda r: (r["date"], r["kind"], r["reference"]))
    balances = dict(opening)
    data = []
    for row in period_rows:
        balances[row["account"]] = (
            flt(balances.get(row["account"]), 2) + flt(row["amount_in"]) - flt(row["amount_out"])
        )
        data.append(
            {
                "date": row["date"],
                "account": row["account"],
                "movement": row["movement"],
                "reference": row["reference"],
                "collector": row["collector"],
                "work_order": row["work_order"],
                "amount_in": flt(row["amount_in"]),
                "amount_out": flt(row["amount_out"]),
                "balance": flt(balances[row["account"]], 2),
            }
        )

    columns = [
        {"label": _("Date"), "fieldname": "date", "fieldtype": "Date", "width": 110},
        {
            "label": _("Account"),
            "fieldname": "account",
            "fieldtype": "Link",
            "options": "Account",
            "width": 260,
        },
        {"label": _("Movement"), "fieldname": "movement", "fieldtype": "Data", "width": 160},
        {"label": _("Reference"), "fieldname": "reference", "fieldtype": "Data", "width": 170},
        {
            "label": _("Collector"),
            "fieldname": "collector",
            "fieldtype": "Link",
            "options": "Installation Team Member",
            "width": 160,
        },
        {
            "label": _("Work Order"),
            "fieldname": "work_order",
            "fieldtype": "Link",
            "options": "Installation Work Order",
            "width": 150,
        },
        {"label": _("In"), "fieldname": "amount_in", "fieldtype": "Currency", "width": 130},
        {"label": _("Out"), "fieldname": "amount_out", "fieldtype": "Currency", "width": 130},
        {"label": _("Balance"), "fieldname": "balance", "fieldtype": "Currency", "width": 140},
    ]

    if from_date:
        opening_text = ", ".join(
            "{0}: {1}".format(acct, frappe.utils.fmt_money(flt(opening.get(acct), 2)))
            for acct in sorted(opening)
        )
        message = _("Opening balance: {0}").format(opening_text or _("No opening movements"))
    else:
        message = _("Opening balance is zero (no From date); all movements are shown.")
    return columns, data, message
