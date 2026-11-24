import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class InstallationFieldReceipt(Document):
    def validate(self):
        work = frappe.get_doc("Installation Work Order", self.work_order)
        member = next((row for row in work.team if row.team_member == self.collector), None)
        if not member or member.role not in ("Technician", "Driver"):
            frappe.throw(_("Choose a technician or driver assigned to this work order."))
        if work.status == "Cancelled":
            frappe.throw(_("Cannot collect for a cancelled installation work order."))
        if flt(self.amount) <= 0:
            frappe.throw(_("Enter a positive collected amount."))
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
            if (payment.docstatus != 1 or payment.payment_type != "Receive"
                    or payment.party_type != "Customer" or payment.party != work.customer
                    or flt(payment.paid_amount, 2) != flt(self.amount, 2)):
                frappe.throw(_("Link a submitted customer receipt matching the customer and amount."))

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
        cash = frappe.db.get_value("Mode of Payment",self.mode_of_payment,"type") == "Cash"
        if not cash:
            return
        from installations.installations.doctype.installation_settings.installation_settings import get_installation_settings

        payment=frappe.get_doc("Payment Entry",self.payment_entry)
        settings=get_installation_settings(payment.company)
        if settings and settings.installation_cash_account:
            if (payment.paid_to!=settings.installation_cash_account
                    or flt(payment.received_amount,2)!=flt(self.amount,2)):
                frappe.throw(_("Post the customer payment to the installation cash custody account for the receipt amount."))
            self.custody_cash_account=settings.installation_cash_account
