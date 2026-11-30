import frappe
from frappe import _
from frappe.model.document import Document


ACCOUNT_TYPES = {
    "service_income_account":"Income",
    "labor_expense_account":"Expense",
    "commission_expense_account":"Expense",
    "transport_expense_account":"Expense",
    "other_expense_account":"Expense",
}


def get_installation_settings(company):
    settings = frappe.get_cached_doc("Installation Settings")
    return settings if company and company == settings.company else None


class InstallationSettings(Document):
    def validate(self):
        if not self.company:
            frappe.throw(_("Choose the company for the installation settings."))
        self.validate_accounts()
        self.validate_treasury_accounts()

    def validate_treasury_accounts(self):
        # Only the main treasury cash account is validated now: the
        # shared installation cash account 1111 was closed out and
        # the Separate/Linked treasury mode removed (Osama,
        # 2026-11-30). Disbursements pay straight from the main
        # treasury; custody is per technician.
        account = self.main_cash_account
        if not account:
            return
        currency = frappe.db.get_value("Company", self.company, "default_currency")
        values = frappe.db.get_value("Account", account,
            ["company", "is_group", "disabled", "account_type", "account_currency"], as_dict=True)
        if (not values or values.company != self.company or values.is_group or values.disabled
                or values.account_type != "Cash" or values.account_currency != currency):
            frappe.throw(_("Use an active cash account in the company currency for the main treasury."))


    def validate_accounts(self):
        for field, root_type in ACCOUNT_TYPES.items():
            account = self.get(field)
            if not account:
                continue
            row = frappe.db.get_value("Account", account,
                ["company","root_type","is_group","disabled"], as_dict=True)
            if not row or row.company != self.company or row.root_type != root_type or row.is_group or row.disabled:
                frappe.throw(_("Choose an enabled {0} ledger account for the settings company in {1}.").format(
                    _(root_type), _(self.meta.get_label(field))))
        if self.installation_cost_center:
            center = frappe.db.get_value("Cost Center", self.installation_cost_center,
                ["company","is_group","disabled"], as_dict=True)
            if not center or center.company != self.company or center.is_group or center.disabled:
                frappe.throw(_("Choose an enabled cost center for the settings company."))
