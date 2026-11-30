import frappe
from frappe import _
from frappe.model.document import Document


ACCOUNT_TYPES = {
    "service_income_account":"Income",
    "parts_expense_account":"Expense",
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
        if self.source_warehouse == self.custody_warehouse:
            frappe.throw(_("Choose different source and custody warehouses."))
        companies = set()
        for name in (self.source_warehouse, self.custody_warehouse):
            warehouse = frappe.db.get_value("Warehouse", name,
                ["company", "is_group", "disabled"], as_dict=True)
            if not warehouse or warehouse.is_group or warehouse.disabled:
                frappe.throw(_("Choose an enabled warehouse that is not a group."))
            companies.add(warehouse.company)
        if len(companies) != 1 or None in companies:
            frappe.throw(_("Both warehouses must belong to the same company."))
        self.company = companies.pop()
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


    def on_update(self):
        orders = frappe.get_all("Installation Work Order", filters={
            "status":["not in",["Closed","Cancelled"]],
            "parts_source_warehouse":["is","not set"],
            "parts_custody_warehouse":["is","not set"],
        }, fields=["name","installation_company","sales_order"])
        sole_company = frappe.db.count("Company") == 1
        for row in orders:
            company = row.installation_company
            if not company and row.sales_order:
                company = frappe.db.get_value("Sales Order", row.sales_order, "company")
            if not company and sole_company:
                company = self.company
            if company != self.company or has_warehouse_history(row.name):
                continue
            frappe.db.set_value("Installation Work Order",row.name,{
                "parts_source_warehouse":self.source_warehouse,
                "parts_custody_warehouse":self.custody_warehouse,
            })


def has_warehouse_history(work_order):
    return any(frappe.db.exists(doctype,{"custom_installation_work_order":work_order,"docstatus":["<",2]})
        for doctype in ("Material Request","Stock Entry"))



def apply_warehouse_defaults(work):
    settings = frappe.get_cached_doc("Installation Settings")
    if not settings.source_warehouse or not settings.custody_warehouse:
        return False
    if work.installation_company and work.installation_company != settings.company:
        return False
    source = work.parts_source_warehouse
    custody = work.parts_custody_warehouse
    if source and custody:
        return True
    if not work.is_new() and has_warehouse_history(work.name):
        return False
    if (source and source != settings.source_warehouse) or (custody and custody != settings.custody_warehouse):
        return False
    work.parts_source_warehouse = source or settings.source_warehouse
    work.parts_custody_warehouse = custody or settings.custody_warehouse
    return True
