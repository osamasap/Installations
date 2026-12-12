"""Collection account resolution.

Cash posts to the one Default Technicians Collections Account chosen by
the administrator on the Company. Every non-cash mode posts to that Mode
of Payment's own default account for the company. Installations never
creates an account and never guesses one.
"""

import frappe
from frappe import _
from frappe.utils import flt

from installations.installations.setup import config


def mode_default_account(company, mode_of_payment):
    if not company or not mode_of_payment:
        return None
    return frappe.db.get_value(
        "Mode of Payment Account",
        {"parent": mode_of_payment, "company": company},
        "default_account",
    )


def configured_collection_account(company, mode_of_payment):
    """Compatibility name: the mode's own default account."""
    return mode_default_account(company, mode_of_payment)


def non_cash_collection_account(company, mode_of_payment):
    return mode_default_account(company, mode_of_payment)


def custody_account_for(collector=None, company=None):
    """The shared Company collections account for cash.

    ``collector`` is accepted for compatibility with older callers; the
    account no longer depends on the person. The collecting employee is
    carried as the Journal Entry party, which is what makes the
    per-person custody balance work on one shared account.
    """
    account = config.collections_account(company)
    if not account:
        frappe.throw(_(
            "Choose the Default Technicians Collections Account on the Company before recording a cash collection."
        ))
    return account


def account_balance(account):
    if not account:
        return 0
    return flt(frappe.db.sql(
        "SELECT COALESCE(SUM(debit - credit), 0) FROM `tabGL Entry` WHERE account = %s AND docstatus = 1",
        account,
    )[0][0], 2)
