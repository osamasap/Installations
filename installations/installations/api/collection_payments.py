"""Receipt vouchers for the Work Order Collections tab.

Nothing is created when a collection is recorded. At Finish Work:
- Cash -> a SUBMITTED Journal Entry debiting the Company Default
  Technicians Collections Account (Employee party = collector) and
  crediting the default receivable account (Customer party).
- Any non-cash mode -> a DRAFT receipt Payment Entry debiting that Mode
  of Payment's own default account for the company. Accounts reviews
  and submits it.
Installations never creates or guesses an account.
"""

import frappe
from frappe import _
from frappe.utils import flt


def build_collection_payment_entry(work, collector, amount, mode_of_payment):
    """Build (do not insert) a draft receipt Payment Entry for a
    collections row. work is the Installation Work Order document."""
    company = work.company or frappe.db.get_default("company")
    is_cash = frappe.db.get_value("Mode of Payment", mode_of_payment, "type") == "Cash"
    paid_to = (
        default_technicians_collections_account(company)
        if is_cash
        else mode_default_account(company, mode_of_payment)
    )
    if not paid_to:
        frappe.throw(_("Set a default account for {0} before recording the collection.").format(mode_of_payment))
    from erpnext.accounts.party import get_party_account

    paid_from = get_party_account("Customer", work.customer, company)
    payment = frappe.new_doc("Payment Entry")
    payment.payment_type = "Receive"
    payment.party_type = "Customer"
    payment.party = work.customer
    payment.company = company
    payment.mode_of_payment = mode_of_payment
    payment.paid_amount = flt(amount)
    payment.received_amount = flt(amount)
    payment.paid_from = paid_from
    payment.paid_to = paid_to
    payment.reference_no = work.name
    payment.reference_date = frappe.utils.today()
    # References: submitted Sales Invoices for this Work Order first
    # (allocate up to each invoice's outstanding), then the Sales Order
    # for any remainder (advance, capped at the order's outstanding).
    # Anything left stays unallocated for the cashier to review.
    remaining = flt(amount)
    invoice_names = set()
    if work.sales_invoice:
        invoice_names.add(work.sales_invoice)
    invoice_names.update(
        frappe.get_all(
            "Sales Invoice",
            filters={"custom_installation_work_order": work.name, "docstatus": 1, "is_return": 0},
            pluck="name",
        )
    )
    if work.sales_order:
        invoice_names.update(
            frappe.get_all(
                "Sales Invoice Item",
                filters={"sales_order": work.sales_order, "docstatus": 1},
                pluck="parent",
            )
        )
    for inv in sorted(invoice_names):
        if remaining <= 0:
            break
        outstanding = flt(frappe.db.get_value("Sales Invoice", inv, "outstanding_amount") or 0)
        if outstanding <= 0:
            continue
        alloc = min(outstanding, remaining)
        payment.append("references", {
            "reference_doctype": "Sales Invoice",
            "reference_name": inv,
            "allocated_amount": alloc,
        })
        remaining -= alloc
    if remaining > 0 and work.sales_order:
        so = frappe.get_doc("Sales Order", work.sales_order)
        so_outstanding = flt(so.grand_total) - flt(so.advance_paid)
        alloc = min(so_outstanding, remaining)
        if alloc > 0:
            payment.append("references", {
                "reference_doctype": "Sales Order",
                "reference_name": work.sales_order,
                "allocated_amount": alloc,
            })
            remaining -= alloc
    return payment


def create_collection_payment_entry(work, row):
    """Insert the DRAFT receipt Payment Entry for a collections row
    and return its name. The technician saving the Work Order has no
    Payment Entry permission, so the voucher is created by the system
    as a DRAFT for Accounts to review and submit (Osama, 2026-11-30:
    only the cash custody Journal Entry posts at once) — no money
    moves until Accounts submits it. It runs as Administrator:
    building the voucher (frappe.new_doc) and inserting it both check
    create permission, and the ignore_permissions flag alone does not
    bypass those checks in this Frappe version, so the user is
    switched for the creation only and restored immediately after."""
    _prev_user = frappe.session.user
    frappe.set_user("Administrator")
    try:
        payment = build_collection_payment_entry(work, row.collector, row.amount, row.mode_of_payment)
        payment.insert(ignore_permissions=True)
    finally:
        frappe.set_user(_prev_user)
    return payment.name


def rebuild_collection_payment_entry(work, row):
    """A collections row changed while its receipt was still a draft:
    drop the old draft voucher and create a fresh one, then point the
    row at it. A submitted receipt is never rebuilt — the row is
    locked by validate_collections instead."""
    if row.payment_entry:
        pe_status = frappe.db.get_value("Payment Entry", row.payment_entry, "docstatus")
        if pe_status == 1:
            frappe.throw(_("This collection is already approved and cannot be changed."))
        if pe_status == 0:
            frappe.delete_doc("Payment Entry", row.payment_entry, ignore_permissions=True)
    pe_name = create_collection_payment_entry(work, row)
    row.payment_entry = pe_name
    frappe.db.set_value(
        "Installation Work Order Collection", row.name, "payment_entry", pe_name
    )
    return pe_name


def default_technicians_collections_account(company):
    """The company's Default Technicians Collections Account (a Custom Field
    on Company, set from the Accounts tab). One shared account for all
    technicians' cash collections — it replaces the per-person custody
    accounts (Osama, 2026-11-30). Returns None when it is not set."""
    return frappe.db.get_value("Company", company, "custom_default_technicians_collections_account")


def mode_default_account(company, mode_of_payment):
    """Account a non-cash collection posts to.

    The Mode of Payment's own default account for the company wins when
    the administrator set one. Payment methods are otherwise untouched:
    with no mode default, the Company's own default bank account (chosen
    by the administrator in the setup wizard) is used, then the default
    cash account, so a fresh install works without configuring modes.
    """
    if not company or not mode_of_payment:
        return None
    account = frappe.db.get_value(
        "Mode of Payment Account",
        {"parent": mode_of_payment, "company": company},
        "default_account",
    )
    if account:
        return account
    return frappe.db.get_value(
        "Company", company, "default_bank_account"
    ) or frappe.db.get_value("Company", company, "default_cash_account")


@frappe.whitelist()
def payment_entry_account_query(doctype, txt, searchfield, start, page_len, filters):
    """Account search for the Payment Entry Paid From / Paid To pickers.

    Same result as the standard picker (accounts of the given types for
    the company, leaf and enabled only) PLUS the company's Default
    Technicians Custody Account, which is always selectable. The
    custody account is Receivable-type, so the standard filter hides
    it in a Receive entry with an Employee party (Paid From allows
    Payable only) — exactly the deposit case, where a technician hands
    collected cash to Accounts. The server already accepts it
    there (validate_party_details exempts Employee); only the picker
    needed widening (Osama, 2026-12-12). The account is read from the
    Company setting, never hardcoded.
    """
    filters = frappe.parse_json(filters) if isinstance(filters, str) else (filters or {})
    company = filters.get("company")
    if not company or not frappe.has_permission("Account", "read"):
        return []

    account_types = [t for t in (filters.get("account_types") or []) if t]
    collections_account = default_technicians_collections_account(company)
    if not account_types and not collections_account:
        return []

    conditions = ["company = %(company)s", "is_group = 0", "disabled = 0"]
    if account_types and collections_account:
        conditions.append(
            "(account_type in %(account_types)s or name = %(collections_account)s)"
        )
    elif account_types:
        conditions.append("account_type in %(account_types)s")
    else:
        conditions.append("name = %(collections_account)s")
    if filters.get("exclude_account"):
        conditions.append("name != %(exclude_account)s")
    conditions.append(
        "(name like %(txt)s or account_name like %(txt)s"
        " or ifnull(account_number, '') like %(txt)s)"
    )

    return frappe.db.sql(
        """
        select name, account_name
        from `tabAccount`
        where {conditions}
        order by
            (case when locate(%(_txt)s, name) > 0
                then locate(%(_txt)s, name) else 99999 end),
            name
        limit %(page_len)s offset %(start)s
        """.format(conditions=" and ".join(conditions)),
        {
            "company": company,
            "account_types": tuple(account_types),
            "collections_account": collections_account,
            "exclude_account": filters.get("exclude_account"),
            "txt": "%%%s%%" % (txt or ""),
            "_txt": (txt or "").replace("%", ""),
            "start": int(start or 0),
            "page_len": int(page_len or 20),
        },
    )


@frappe.whitelist()
def get_technicians_collections_account(company):
    """The company's Default Technicians Collections Account and its
    currency, for pre-filling Paid From on a Receive Payment Entry
    with an Employee party (depositing a technician's collected
    cash). Read from the Company setting, never hardcoded
    (Osama, 2026-12-12). Returns {} when not configured."""
    if not company or not frappe.has_permission("Account", "read"):
        return {}
    account = default_technicians_collections_account(company)
    if not account:
        return {}
    return {
        "account": account,
        "account_currency": frappe.db.get_value("Account", account, "account_currency"),
    }


@frappe.whitelist()
def get_employee_custody_balance(company, employee):
    """Live custody balance an Employee holds on the Company's Default
    Technicians Collections Account, for display beside the employee
    name on a Payment Entry (Osama, 2026-12-13). Same GL source as
    the technician custody badge. Read-only; returns {} when the
    account setting is empty or the caller cannot open Payment Entry.
    """
    if not company or not employee:
        return {}
    if not frappe.has_permission("Payment Entry", "read"):
        return {}
    account = default_technicians_collections_account(company)
    if not account:
        return {}
    balance = frappe.db.sql(
        """
        SELECT COALESCE(SUM(debit - credit), 0)
        FROM `tabGL Entry`
        WHERE account = %s AND party_type = 'Employee' AND party = %s AND docstatus = 1
        """,
        (account, employee),
    )[0][0]
    return {
        "balance": flt(balance),
        "account": account,
        "currency": frappe.db.get_value("Company", company, "default_currency"),
    }


def is_cash_mode(mode_of_payment):
    """True when the Mode of Payment is a Cash mode (its collections
    settle through the custody Journal Entry, not a Payment Entry)."""
    return frappe.db.get_value("Mode of Payment", mode_of_payment, "type") == "Cash"


def build_cash_custody_journal_entry(work, row):
    """Build (do not insert) the draft custody Journal Entry for a cash
    collections row. Debit the company's default technicians custody
    account (Employee party = the collecting technician), credit the
    company's default receivable account (Customer party). This is the
    entry Osama showed on 2026-11-30: the technician holds the cash,
    so the custody account is debited and the customer's debt is
    credited. The per-person custody accounts are no longer used —
    one shared default account carries every technician's cash, and
    the Employee party is what tells them apart."""
    company = work.company or frappe.db.get_default("company")
    custody = default_technicians_collections_account(company)
    if not custody:
        frappe.throw(_("Set the Default Technicians Collections Account on the Company before finishing the work."))
    receivable = frappe.db.get_value("Company", company, "default_receivable_account")
    if not receivable:
        frappe.throw(_("Set the Default Receivable Account on the Company before finishing the work."))
    employee = row.collector
    if not employee or not frappe.db.exists("Employee", employee):
        frappe.throw(_("Choose a collecting employee before finishing the work."))
    je = frappe.new_doc("Journal Entry")
    je.voucher_type = "Journal Entry"
    je.company = company
    je.posting_date = frappe.utils.today()
    je.user_remark = _("Cash collection on {0}").format(work.name)
    je.append("accounts", {
        "account": custody,
        "party_type": "Employee",
        "party": employee,
        "debit_in_account_currency": flt(row.amount),
    })
    je.append("accounts", {
        "account": receivable,
        "party_type": "Customer",
        "party": work.customer,
        "credit_in_account_currency": flt(row.amount),
    })
    return je


def create_cash_custody_journal_entry(work, row, submit=False):
    """Insert the custody Journal Entry for a cash collections row and
    return its name. Runs as Administrator: the technician saving the
    Work Order has no Journal Entry permission, so the voucher is
    created by the system. At Finish Work it is SUBMITTED at once
    — the money moves when the
    technician presses Finish Work, and Accounts does not review it
    first. A rebuild (an amount corrected before Finish Work) stays
    a draft (submit=False)."""
    _prev_user = frappe.session.user
    frappe.set_user("Administrator")
    try:
        je = build_cash_custody_journal_entry(work, row)
        je.insert(ignore_permissions=True)
        if submit:
            je.submit()
    finally:
        frappe.set_user(_prev_user)
    return je.name


def rebuild_cash_custody_journal_entry(work, row):
    """A collections row changed while its custody entry was still a
    draft: drop the old draft voucher and create a fresh one, then
    point the row at it. A submitted entry is never rebuilt — the row
    is locked by validate_collections instead."""
    if row.journal_entry:
        je_status = frappe.db.get_value("Journal Entry", row.journal_entry, "docstatus")
        if je_status == 1:
            frappe.throw(_("This collection is already approved and cannot be changed."))
        if je_status == 0:
            frappe.delete_doc("Journal Entry", row.journal_entry, ignore_permissions=True)
    je_name = create_cash_custody_journal_entry(work, row)
    row.journal_entry = je_name
    frappe.db.set_value(
        "Installation Work Order Collection", row.name, "journal_entry", je_name
    )
    return je_name


def validate_finish_work_vouchers(work):
    """Block Finish Work when a collection cannot post.

    Cash needs the Company Default Technicians Collections Account and
    receivable account; every non-cash mode needs its own Mode of Payment
    default account. The collector must be an active technician/driver
    Employee in the Work Order company. This prevents a finished order
    with a silently unposted collection.
    """
    from installations.installations.api.employee_assignment import employee_can_collect

    company = work.company or frappe.db.get_default("company")
    for row in work.get("collections") or []:
        if row.payment_entry or row.journal_entry:
            continue
        if not employee_can_collect(row.collector, company):
            frappe.throw(_("Only an active technician or driver employee can collect."))
        employee_company = frappe.db.get_value("Employee", row.collector, "company")
        if employee_company != company:
            frappe.throw(_("The collecting employee belongs to another company."))
        mode = frappe.db.get_value(
            "Mode of Payment", row.mode_of_payment, ["type", "enabled"], as_dict=True
        )
        if not mode or not mode.enabled:
            frappe.throw(_("Choose an enabled mode of payment."))
        if mode.type == "Cash":
            collections_account = default_technicians_collections_account(company)
            if not collections_account:
                frappe.throw(
                    _("Set the Default Technicians Collections Account on the Company before finishing the work.")
                )
            if frappe.db.get_value("Account", collections_account, "account_type") != "Receivable":
                frappe.throw(
                    _(
                        "The Default Technicians Collections Account must be a "
                        "Receivable-type account so cash collections can carry "
                        "the collecting employee as party. Ask Accounts to fix "
                        "the Company setting before finishing the work."
                    )
                )
            if not frappe.db.get_value("Company", company, "default_receivable_account"):
                frappe.throw(
                    _("Set the Default Receivable Account on the Company before finishing the work.")
                )
        elif not mode_default_account(company, row.mode_of_payment):
            frappe.throw(
                _("Set a default account for {0} before finishing the work.").format(
                    row.mode_of_payment
                )
            )


def create_finish_work_vouchers(work):
    """Create one voucher per collection row at Finish Work.

    Cash becomes a submitted Journal Entry to the Company collections
    account with the collecting Employee as party. Non-cash becomes a
    draft Payment Entry to the Mode of Payment default account for
    Accounts to review. Setup is validated first; an unexpected voucher
    failure raises so the finish does not silently leave money unposted.
    """
    validate_finish_work_vouchers(work)
    for row in work.get("collections") or []:
        if row.payment_entry or row.journal_entry:
            continue
        if is_cash_mode(row.mode_of_payment):
            je_name = create_cash_custody_journal_entry(work, row, submit=True)
            row.journal_entry = je_name
            frappe.db.set_value(
                "Installation Work Order Collection", row.name, "journal_entry", je_name
            )
        else:
            pe_name = create_collection_payment_entry(work, row)
            row.payment_entry = pe_name
            frappe.db.set_value(
                "Installation Work Order Collection", row.name, "payment_entry", pe_name
            )


@frappe.whitelist()
def get_my_custody_balance():
    """The logged-in collector Employee's balance on the Company account."""
    if frappe.session.user in ("Guest", "Administrator"):
        return None
    roles = set(frappe.get_roles(frappe.session.user))
    if "Installation Technician" not in roles:
        return None
    if roles & {"System Manager", "Installation Manager"}:
        return None
    employees = frappe.get_all(
        "Employee",
        filters={"user_id": frappe.session.user},
        fields=["name", "company", "designation", "status"],
    )
    if len(employees) != 1:
        return None
    employee = employees[0]
    from installations.installations.api.employee_assignment import employee_can_collect

    if not employee_can_collect(employee.name, employee.company):
        return None
    company = employee.company or frappe.db.get_default("company")
    custody = default_technicians_collections_account(company)
    if not custody:
        return None
    balance = frappe.db.sql(
        """
        SELECT COALESCE(SUM(debit - credit), 0)
        FROM `tabGL Entry`
        WHERE account = %s AND party_type = 'Employee' AND party = %s AND docstatus = 1
        """,
        (custody, employee.name),
    )[0][0]
    return {
        "balance": flt(balance),
        "account": custody,
        "currency": frappe.db.get_value("Company", company, "default_currency"),
    }
