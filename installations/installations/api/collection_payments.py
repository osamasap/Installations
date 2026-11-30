"""Receipt vouchers for the Work Order Collections tab.

Each collections row is a field collection (cash or another mode of
payment taken from the customer by the technician/driver). Saving the
Work Order creates a DRAFT receipt Payment Entry for the row — the
standard Accounts receipt entry (Payment Entry, Receive) — with the
cash posting to the collector's own custody account. Accounts reviews
the draft and submits it; the money only moves on submit.

This mirrors settle_receipt() in the Field Receipt controller (same
paid_to resolution and the same invoice-then-sales-order allocation,
both capped at the outstanding amount, excess left unallocated for
the cashier). It is kept as a separate helper so the proven Field
Receipt flow is not touched.
"""

import frappe
from frappe import _
from frappe.utils import flt


def build_collection_payment_entry(work, collector, amount, mode_of_payment):
    """Build (do not insert) a draft receipt Payment Entry for a
    collections row. work is the Installation Work Order document."""
    company = work.installation_company or frappe.db.get_default("company")
    # paid_to: the collector's own custody account for cash collections
    # (falls back to the shared installation cash account when the
    # member has none linked), else the Mode of Payment's default
    # account for this company. For a NON-cash mode with no configured
    # default account there is no safe fallback — falling back to the
    # company's first Cash account once posted a cheque to a driver's
    # custody account — so refuse instead of guessing.
    paid_to = None
    is_cash = frappe.db.get_value("Mode of Payment", mode_of_payment, "type") == "Cash"
    if is_cash:
        from installations.installations.api.installation_treasury import custody_account_for

        paid_to = custody_account_for(collector, company)
    if not paid_to:
        paid_to = frappe.db.get_value(
            "Mode of Payment Account",
            {"parent": mode_of_payment, "company": company},
            "default_account",
        )
    if not paid_to and is_cash:
        paid_to = frappe.db.get_value(
            "Account",
            {"company": company, "account_type": "Cash", "is_group": 0, "disabled": 0},
            "name",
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
    """Insert the draft receipt Payment Entry for a collections row and
    return its name. The technician saving the Work Order has no
    Payment Entry permission, so the voucher is created by the system
    as a DRAFT — Accounts reviews and submits it, and no money moves
    until then. It runs as Administrator: building the voucher
    (frappe.new_doc) and inserting it both check create permission,
    and the ignore_permissions flag alone does not bypass those
    checks in this Frappe version, so the user is switched for the
    creation only and restored immediately after."""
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
