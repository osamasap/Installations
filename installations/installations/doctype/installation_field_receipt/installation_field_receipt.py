import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class InstallationFieldReceipt(Document):
    def validate(self):
        work = frappe.get_doc("Installation Work Order", self.work_order)
        from installations.installations.doctype.installation_work_order.installation_work_order import (
            team_assignments,
        )

        member = next((row for row in team_assignments(work) if row.team_member == self.collector), None)
        if not member or member.role not in ("Technician", "Driver"):
            frappe.throw(_("Choose a technician or driver assigned to this work order."))
        if work.status in ("Closed", "Cancelled"):
            if self.is_new():
                frappe.throw(_("Cannot collect for a closed or cancelled installation work order."))
            # An existing draft receipt on a closed/cancelled order may
            # only be settled: a Payment Entry linked and the receipt
            # submitted. The money was already collected before the order
            # closed, so it must stay settleable instead of being
            # stranded. The amount and the collector must not change.
            old = frappe.db.get_value("Installation Field Receipt", self.name,
                ["amount", "collector"], as_dict=True)
            if old and (flt(old.amount) != flt(self.amount) or old.collector != self.collector):
                frappe.throw(_("Cannot change the amount or collector of a receipt on a closed or cancelled installation work order."))
        if flt(self.amount) <= 0:
            frappe.throw(_("Enter a positive collected amount."))
        # Over-collection: the total collected for the Work Order must not
        # pass the amount to collect (see visit_summary). When the amount
        # to collect is unknown or zero there is no target to check
        # against, so the receipt is allowed as-is. An existing draft
        # receipt contributes its old amount to the summary, so it is
        # subtracted before adding the new amount.
        from installations.installations.api.visit_summary import visit_summary

        summary = visit_summary(work)
        due = summary["amount_to_collect"]
        if due:
            received = flt(summary["amount_received"])
            if not self.is_new():
                received -= flt(
                    frappe.db.get_value(
                        "Installation Field Receipt", self.name, "amount"
                    )
                    or 0
                )
            if received + flt(self.amount) > flt(due):
                frappe.throw(
                    _("Collected amount cannot exceed the amount due ({0}).").format(due)
                )
        if not {"Accounts User", "Accounts Manager", "System Manager", "Installation Manager"}.intersection(frappe.get_roles()):
            from installations.installations.api.schedule_access import get_member_login

            user = get_member_login(self.collector)
            if user != frappe.session.user:
                frappe.throw(_("Select your own team member record."))
            if self.payment_entry:
                frappe.throw(_("The cashier must link the settlement payment."))
        if self.payment_entry:
            payment = frappe.get_doc("Payment Entry", self.payment_entry)
            payment.check_permission("read")
            # A draft payment may be linked (e.g. created by "Settle this
            # receipt"); it must be submitted before this receipt itself
            # is submitted — see before_submit().
            if (payment.payment_type != "Receive"
                    or payment.party_type != "Customer" or payment.party != work.customer
                    or flt(payment.paid_amount, 2) != flt(self.amount, 2)):
                frappe.throw(_("Link a customer receipt matching the customer and amount."))

            self.validate_settlement_reference(work, payment)

    def validate_settlement_reference(self, work, payment):
        if work.installation_company and payment.company != work.installation_company:
            frappe.throw(_("The settlement company must match the installation work order."))
        if payment.mode_of_payment and payment.mode_of_payment != self.mode_of_payment:
            frappe.throw(_("The settlement payment method must match the field receipt."))
        for row in payment.references:
            if row.reference_doctype == "Sales Order" and row.reference_name == work.sales_order:
                continue
            if row.reference_doctype == "Sales Invoice":
                data = frappe.db.get_value("Sales Invoice", row.reference_name,
                    ["custom_installation_work_order"], as_dict=True)
                if data and (row.reference_name == work.sales_invoice or data.custom_installation_work_order == work.name):
                    continue
                if work.sales_order and frappe.db.exists("Sales Invoice Item", {
                    "parent":row.reference_name,"sales_order":work.sales_order}):
                    continue
            frappe.throw(_("The payment reference must belong to this work order."))

    def before_submit(self):
        self.custody_cash_account = None
        self.treasury_entry = None
        if not self.payment_entry:
            frappe.throw(_("Link the submitted settlement payment before settling this field receipt."))
        payment = frappe.get_doc("Payment Entry", self.payment_entry)
        if payment.docstatus != 1:
            frappe.throw(_("Submit the settlement payment before submitting this field receipt."))
        cash = frappe.db.get_value("Mode of Payment",self.mode_of_payment,"type") == "Cash"
        if not cash:
            return
        from installations.installations.doctype.installation_settings.installation_settings import get_installation_settings

        settings=get_installation_settings(payment.company)
        if settings and settings.installation_cash_account:
            if (payment.paid_to!=settings.installation_cash_account
                    or flt(payment.received_amount,2)!=flt(self.amount,2)):
                frappe.throw(_("Post the customer payment to the installation cash custody account for the receipt amount."))
            self.custody_cash_account=settings.installation_cash_account


@frappe.whitelist()
def settle_receipt(receipt_name):
    """Create a Payment Entry DRAFT pre-filled from this Field Receipt.

    One click for the cashier: customer, amount, cash/bank account and
    references are filled in from the Work Order and the receipt, and
    the new Payment Entry is linked back to the receipt. The entry is
    left as a DRAFT — the cashier reviews and submits it, then submits
    this receipt (before_submit requires the payment to be submitted).
    """
    receipt = frappe.get_doc("Installation Field Receipt", receipt_name)
    receipt.check_permission("write")
    if receipt.payment_entry:
        frappe.throw(_("This receipt is already settled by {0}.").format(receipt.payment_entry))
    if flt(receipt.amount) <= 0:
        frappe.throw(_("Enter a positive collected amount."))
    work = frappe.get_doc("Installation Work Order", receipt.work_order)
    company = work.installation_company or frappe.db.get_default("company")
    # paid_to: installation cash account for cash collections, else the
    # Mode of Payment's default account for this company, else the
    # company's first Cash account.
    paid_to = None
    is_cash = frappe.db.get_value("Mode of Payment", receipt.mode_of_payment, "type") == "Cash"
    if is_cash:
        from installations.installations.doctype.installation_settings.installation_settings import (
            get_installation_settings,
        )

        settings = get_installation_settings(company)
        if settings:
            paid_to = settings.installation_cash_account
    if not paid_to:
        paid_to = frappe.db.get_value(
            "Mode of Payment Account",
            {"parent": receipt.mode_of_payment, "company": company},
            "default_account",
        )
    if not paid_to:
        paid_to = frappe.db.get_value(
            "Account",
            {"company": company, "account_type": "Cash", "is_group": 0, "disabled": 0},
            "name",
        )
    if not paid_to:
        frappe.throw(_("Set a cash account for {0} before settling.").format(receipt.mode_of_payment))
    from erpnext.accounts.party import get_party_account

    paid_from = get_party_account("Customer", work.customer, company)
    payment = frappe.new_doc("Payment Entry")
    payment.payment_type = "Receive"
    payment.party_type = "Customer"
    payment.party = work.customer
    payment.company = company
    payment.mode_of_payment = receipt.mode_of_payment
    payment.paid_amount = flt(receipt.amount)
    payment.received_amount = flt(receipt.amount)
    payment.paid_from = paid_from
    payment.paid_to = paid_to
    payment.reference_no = receipt.receipt_reference or receipt.name
    payment.reference_date = receipt.receipt_date or frappe.utils.today()
    # References: submitted Sales Invoices for this Work Order first
    # (allocate up to each invoice's outstanding), then the Sales Order
    # for any remainder (advance). Anything left stays unallocated for
    # the cashier to review.
    remaining = flt(receipt.amount)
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
        # Cap the advance at the Sales Order's outstanding (grand total
        # minus advance already paid). A receipt can be larger than the
        # order (e.g. it covers an invoice not yet created, or a
        # collection target) — forcing the whole remainder onto the
        # order makes the Payment Entry fail with "allocated amount
        # cannot be greater than the amount due". Anything left stays
        # unallocated for the cashier to review.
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
    payment.insert(ignore_permissions=False)
    receipt.payment_entry = payment.name
    receipt.save(ignore_permissions=False)
    return {"payment_entry": payment.name}

