"""Collection account helpers.

The Installation Treasury page and the custody settlement (Reconcile
Collector) were removed (Osama, 2026-11-30): collections now post
straight to the configured collection account via a draft Payment
Entry, and deposits are standard accounting entries.
What stays here is what collections still need: the collector's
cash custody account, the configured InstaPay/electronic-wallet
account resolution, and a GL balance reader.
"""

import frappe
from frappe import _
from frappe.utils import flt


COLLECTION_CHANNEL_COMPANY_FIELDS = {
    "InstaPay": "custom_default_instapay_account",
    "Electronic Wallet": "custom_default_electronic_wallet_account",
}


def configured_collection_account(company, mode_of_payment):
    """Company account configured for a classified collection mode.

    The Mode of Payment carries an Installation Collection Channel
    classification (InstaPay or Electronic Wallet), so the posting
    code never has to match a payment-mode name in any language.
    Returns None for an unclassified mode, a missing classification
    field, or an empty Company setting.
    """
    if not company or not mode_of_payment:
        return None
    if not frappe.db.has_column(
        "Mode of Payment", "custom_installation_collection_channel"
    ):
        return None
    channel = frappe.db.get_value(
        "Mode of Payment",
        mode_of_payment,
        "custom_installation_collection_channel",
    )
    fieldname = COLLECTION_CHANNEL_COMPANY_FIELDS.get(channel)
    if not fieldname or not frappe.db.has_column("Company", fieldname):
        return None
    return frappe.db.get_value("Company", company, fieldname)


def non_cash_collection_account(company, mode_of_payment):
    """Paid-to account for a non-cash installation collection.

    A mode classified as InstaPay or Electronic Wallet posts to the
    matching account configured on the Company, next to the Default
    Technicians Custody Account. If that setting is empty (or the
    mode is not classified), fall back to the Mode of Payment's
    default account for the company.
    """
    return configured_collection_account(company, mode_of_payment) or frappe.db.get_value(
        "Mode of Payment Account",
        {"parent": mode_of_payment, "company": company},
        "default_account",
    )


def custody_account_for(collector, company=None):
    """Cash custody account for one collector (technician/driver).

    The member's own custody account when one is linked on their
    Installation Team Member record, else the linked Employee's
    custody account (one person, one account). There is NO shared
    department fallback any more: the shared Installation Treasury
    account 1111 was closed out (Osama, 2026-11-30) and custody is
    per technician only. A collector with no linked custody account
    cannot record a collection until one is linked for them.
    """
    account = frappe.db.get_value("Installation Team Member", collector, "custody_account")
    if account:
        return account
    employee = frappe.db.get_value("Installation Team Member", collector, "employee")
    if employee:
        account = frappe.db.get_value("Employee", employee, "custody_account")
        if account:
            return account
    member_name = frappe.db.get_value("Installation Team Member", collector, "member_name") or collector
    frappe.throw(
        _("Link a custody account for {0} before recording a collection.").format(member_name)
    )


def account_balance(account):
    if not account:
        return 0
    return flt(frappe.db.sql(
        "SELECT COALESCE(SUM(debit - credit), 0) FROM `tabGL Entry` WHERE account = %s AND docstatus = 1",
        account,
    )[0][0], 2)
