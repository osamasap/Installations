# Copyright (c) 2026, ITCEG and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from installations.installations.api.expense_requests import (
    company_scope,
    finance,
    make_disbursement,
)
from installations.installations.api.schedule_access import _is_manager


def installation_treasury_balance():
    """Current GL balance of the cash account a disbursement is paid
    from: the installation cash account in Separate mode, the main
    treasury cash account in Linked mode. Deferred imports."""
    from installations.installations.api.expense_requests import disbursement_cash_account
    from installations.installations.api.installation_treasury import account_balance

    settings = frappe.get_cached_doc("Installation Settings")
    return account_balance(disbursement_cash_account(settings))


def treasury_mode_is_linked():
    settings = frappe.get_cached_doc("Installation Settings")
    return bool(settings) and (settings.get("treasury_mode") or "Separate") == "Linked"


def query_permissions(user=None):
    """List scoping: the manager sees every permit, finance sees the
    permits of their companies, everyone else sees nothing."""
    user = user or frappe.session.user
    if _is_manager(user):
        return ""
    if finance(user):
        companies = company_scope(user)
        if not companies:
            return "1 = 0"
        return "`tabInstallation Disbursement Permit`.company in (" + ", ".join(
            frappe.db.escape(c) for c in companies
        ) + ")"
    return "1 = 0"


def document_permission(doc, user=None, **kwargs):
    user = user or frappe.session.user
    if _is_manager(user):
        return True
    if finance(user):
        return doc.company in company_scope(user)
    return False


class InstallationDisbursementPermit(Document):
    def validate(self):
        if not self.requests:
            frappe.throw(_("Add at least one expense request to disburse."))
        seen = set()
        total = 0.0
        for row in self.requests:
            if not row.expense_request:
                frappe.throw(_("Select an expense request in every row."))
            if row.expense_request in seen:
                frappe.throw(
                    _("Expense request {0} is listed twice.").format(row.expense_request)
                )
            seen.add(row.expense_request)
            # Lock the request so nobody can pay it while this permit
            # is being saved or submitted.
            req = frappe.db.get_value(
                "Installation Expense Request",
                row.expense_request,
                ["status", "journal_entry", "company", "category", "amount", "team_member"],
                as_dict=True,
                for_update=True,
            )
            if not req:
                frappe.throw(
                    _("Expense request {0} does not exist.").format(row.expense_request)
                )
            if req.status != "Approved" or req.journal_entry:
                frappe.throw(
                    _("Expense request {0} is not an approved unpaid request.").format(
                        row.expense_request
                    )
                )
            row.category = req.category
            row.amount = flt(req.amount, 2)
            # Show the technician's name, not the member number.
            row.team_member = (
                frappe.db.get_value("Installation Team Member", req.team_member, "member_name")
                or req.team_member
            )
            total += flt(req.amount, 2)
            req_company = req.company or frappe.db.get_single_value(
                "Installation Settings", "company"
            )
            if not self.company:
                self.company = req_company
            elif req_company and req_company != self.company:
                frappe.throw(_("All expense requests must belong to the same company."))
        if not self.company:
            frappe.throw(_("Could not determine the company for this permit."))
        self.total_amount = flt(total, 2)
        # Snapshot the live balance of the cash account the permit
        # will disburse from (installation cash in Separate mode,
        # main treasury in Linked mode) so the treasurer sees it next
        # to the total (refreshed on every save).
        self.treasury_balance = installation_treasury_balance()

    def before_submit(self):
        # Do not disburse more than the funding cash account holds
        # (installation cash in Separate mode, main treasury in
        # Linked mode). The balance is read fresh here, so a funding
        # transfer posted after the draft was made is honoured, and a
        # second permit submitted in the meantime is already reflected.
        balance = installation_treasury_balance()
        self.treasury_balance = balance
        if flt(balance, 2) < flt(self.total_amount, 2):
            if treasury_mode_is_linked():
                frappe.throw(
                    _(
                        "Main treasury balance ({0}) is less than this permit total ({1}). Fund the main treasury before submitting."
                    ).format(
                        frappe.utils.fmt_money(balance), frappe.utils.fmt_money(self.total_amount)
                    )
                )
            frappe.throw(
                _(
                    "Installation treasury balance ({0}) is less than this permit total ({1}). Fund the installation treasury before submitting."
                ).format(
                    frappe.utils.fmt_money(balance), frappe.utils.fmt_money(self.total_amount)
                )
            )

    def on_submit(self):
        # One Journal Entry per selected request, created and submitted
        # automatically. make_disbursement re-validates that the request
        # is still approved and unpaid; if any request was paid in the
        # meantime the whole submit fails and rolls back, so there is
        # never a partial disbursement.
        for row in self.requests:
            entry = make_disbursement(row.expense_request)
            entry.insert(ignore_permissions=True)
            entry.submit()
            row.journal_entry = entry.name
            frappe.db.set_value(row.doctype, row.name, "journal_entry", entry.name)

    def on_cancel(self):
        for row in self.requests:
            if not row.journal_entry:
                continue
            entry = frappe.get_doc("Journal Entry", row.journal_entry)
            if entry.docstatus == 1:
                entry.cancel()
            row.journal_entry = None
            frappe.db.set_value(row.doctype, row.name, "journal_entry", None)
