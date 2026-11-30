"""Custody account for an Employee (any employee, not only the
installation team).

One person, one custody account: when an employee starts holding
custody — a new employee, or an existing one — the button on the
Employee form creates a Cash account for them in the Chart of Accounts
(under the company's Cash In Hand group, next free number, named
"عهدة {employee_name}") and links it to the employee. When the
employee is already linked to an Installation Team Member that has a
custody account, that account is linked instead of creating a
duplicate.
"""

import frappe
from frappe import _


@frappe.whitelist()
def create_employee_custody_account(employee):
    """Create (or link) a Cash custody account for an Employee.

    Returns the account name. The Employee form saves it into the
    custody_account field.
    """
    emp = frappe.get_doc("Employee", employee)
    emp.check_permission("write")
    if emp.custody_account:
        return emp.custody_account
    # Reuse the Installation Team Member's custody account when this
    # employee is on the installation team (one person, one account).
    member_account = frappe.db.get_value(
        "Installation Team Member",
        {"employee": emp.name},
        "custody_account",
    )
    if member_account:
        emp.custody_account = member_account
        emp.save()
        return member_account
    company = emp.company
    if not company:
        frappe.throw(_("Set the employee's company first."))
    # Parent: the Cash In Hand group that already holds the
    # per-technician custody accounts for this company (e.g. the
    # 1113-1116 accounts under 1100), else any Cash group for the
    # company. The shared installation cash account 1111 is gone
    # (Osama, 2026-11-30) and must not be used as the parent source.
    parent = None
    member_account = frappe.db.get_value(
        "Installation Team Member", {"custody_account": ["is", "set"]}, "custody_account"
    )
    if member_account:
        parent = frappe.db.get_value("Account", member_account, "parent_account")
        if parent:
            parent_company = frappe.db.get_value("Account", parent, "company")
            if parent_company != company:
                parent = None
    if not parent:
        parent = frappe.db.get_value(
            "Account",
            {"company": company, "is_group": 1, "account_type": "Cash"},
            "name",
        )
    if not parent:
        frappe.throw(_("Set up a Cash In Hand group account for {0} first.").format(company))
    numbers = []
    for row in frappe.get_all("Account", filters={"parent_account": parent}, fields=["account_number"]):
        try:
            numbers.append(int(row.account_number))
        except (TypeError, ValueError):
            continue
    next_number = str(max(numbers) + 1) if numbers else "1"
    doc = frappe.get_doc({
        "doctype": "Account",
        # Same naming as the installation team custody accounts
        # (1113-1116): "عهدة {name}".
        "account_name": "عهدة {0}".format(emp.employee_name),
        "account_number": next_number,
        "parent_account": parent,
        "company": company,
        "account_type": "Cash",
        "is_group": 0,
    })
    doc.insert()
    emp.custody_account = doc.name
    emp.save()
    return doc.name
