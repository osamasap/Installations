"""Cash custody + disbursement balance helpers.

The Installation Treasury page and the custody settlement (Reconcile
Collector) were removed (Osama, 2026-11-30): collections now post
straight to the collector's custody account via a draft Payment
Entry, and deposits/disbursements are standard accounting entries.
What stays here is what the collection and the Disbursement Permit
still need: the collector's custody account, a GL balance reader,
and the permit's disbursement balance.
"""

import frappe
from frappe import _
from frappe.utils import flt

from installations.installations.doctype.installation_settings.installation_settings import get_installation_settings


def custody_account_for(collector, company=None):
    """Cash custody account for one collector (technician/driver).

    The member's own custody account when one is linked on their
    Installation Team Member record, else the linked Employee's
    custody account (one person, one account), else the shared
    installation cash account from Installation Settings. Cash
    receipts settle into this account.
    """
    account = frappe.db.get_value("Installation Team Member", collector, "custody_account")
    if account:
        return account
    employee = frappe.db.get_value("Installation Team Member", collector, "employee")
    if employee:
        account = frappe.db.get_value("Employee", employee, "custody_account")
        if account:
            return account
    if company:
        settings = get_installation_settings(company)
        if settings:
            return settings.installation_cash_account
    return frappe.db.get_single_value("Installation Settings", "installation_cash_account")


def account_balance(account):
    if not account:
        return 0
    return flt(frappe.db.sql(
        "SELECT COALESCE(SUM(debit - credit), 0) FROM `tabGL Entry` WHERE account = %s AND docstatus = 1",
        account,
    )[0][0], 2)


@frappe.whitelist()
def get_disbursement_cash_balance():
    """Balance of the cash account a Disbursement Permit will pay
    from (installation cash in Separate mode, main treasury cash in
    Linked mode), plus whether the mode is Linked, so the permit
    form shows the right balance and warning."""
    from installations.installations.api.expense_requests import disbursement_cash_account

    settings = frappe.get_cached_doc("Installation Settings")
    linked = bool(settings) and (settings.get("treasury_mode") or "Separate") == "Linked"
    return {
        "balance": account_balance(disbursement_cash_account(settings)),
        "linked": linked,
    }
