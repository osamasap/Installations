"""Compatibility endpoint for the shared collections account.

Installations never creates an account. Cash collections for every
technician and driver post to the one Default Technicians Collections
Account the administrator chose on the Company, with the collecting
employee as party.
"""

import frappe
from frappe import _

from installations.installations.setup import config


@frappe.whitelist()
def create_employee_custody_account(employee=None, company=None):
    """Return the configured shared account; create nothing."""
    if not set(frappe.get_roles()).intersection(
        {"System Manager", "Installation Manager", "Accounts Manager"}
    ):
        frappe.throw(_("Only a manager can view the collections account setting."), frappe.PermissionError)
    if not company and employee:
        company = frappe.db.get_value("Employee", employee, "company")
    account = config.collections_account(company)
    if not account:
        frappe.throw(_(
            "Choose the Default Technicians Collections Account on the Company. Installations does not create accounts."
        ))
    return account
