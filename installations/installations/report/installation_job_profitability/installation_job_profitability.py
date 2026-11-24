from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import flt

from installations.installations.api.management_reports import performance


def execute(filters=None):
    if "System Manager" not in frappe.get_roles():
        frappe.throw(_("You need accounting access to view job profitability."), frappe.PermissionError)
    filters = filters or {}
    orders = frappe.get_all("Installation Work Order", filters={"name":filters["work_order"]} if filters.get("work_order") else {},
        fields=["name","customer","sales_order","sales_invoice","service_item","installation_company","status"],
        order_by="creation desc")
    by_order = {row.name: row for row in orders}
    sale_owners = {row.sales_order:row.name for row in orders if row.sales_order}
    legacy_invoices = {row.sales_invoice:row.name for row in orders if row.sales_invoice}
    invoices = frappe.qb.DocType("Sales Invoice")
    lines = frappe.qb.DocType("Sales Invoice Item")
    income = defaultdict(float)
    parent_links = {row.name:row.custom_installation_work_order for row in frappe.get_all(
        "Sales Invoice", filters={"docstatus":1,"custom_installation_work_order":["is","set"]},
        fields=["name","custom_installation_work_order"])}
    for linked, invoice, original, sale, item, amount in (
        frappe.qb.from_(invoices).join(lines).on(lines.parent==invoices.name)
        .select(invoices.custom_installation_work_order, invoices.name, invoices.return_against, lines.sales_order, lines.item_code, lines.base_net_amount)
        .where(invoices.docstatus==1).run()
    ):
        name = linked or sale_owners.get(sale) or legacy_invoices.get(invoice) or parent_links.get(original)
        if name not in by_order:
            continue
        order = by_order[name]
        if order.sales_order and sale and item != order.service_item:
            continue
        income[name] += flt(amount)
    stock = frappe.qb.DocType("Stock Entry")
    gl = frappe.qb.DocType("GL Entry")
    account = frappe.qb.DocType("Account")
    materials = defaultdict(float)
    for name, debit, credit in (
        frappe.qb.from_(stock).join(gl).on((stock.name==gl.voucher_no)&(gl.voucher_type=="Stock Entry"))
        .join(account).on(account.name==gl.account)
        .select(stock.custom_installation_work_order,gl.debit,gl.credit)
        .where((stock.docstatus==1)&(stock.custom_installation_movement=="Consumption")
            &(gl.is_cancelled==0)&(account.root_type=="Expense")).run()
    ):
        materials[name] += flt(debit)-flt(credit)
    details = frappe.qb.DocType("Timesheet Detail")
    hours, labor = defaultdict(float), defaultdict(float)
    for name, duration, cost in (
        frappe.qb.from_(details).select(details.custom_installation_work_order,details.hours,details.base_costing_amount)
        .where((details.docstatus==1)&details.custom_installation_work_order.isnotnull()).run()
    ):
        hours[name] += flt(duration)
        labor[name] += flt(cost)
    requests = frappe.qb.DocType("Installation Expense Request")
    journal = frappe.qb.DocType("Journal Entry")
    disbursements = defaultdict(float)
    for name, amount in (
        frappe.qb.from_(requests).join(journal).on(journal.name==requests.journal_entry)
        .select(requests.work_order,requests.amount)
        .where((requests.status=="Paid")&(journal.docstatus==1)&requests.work_order.isnotnull()).run()
    ):
        disbursements[name] += flt(amount)
    compensation = defaultdict(float)
    for row in performance():
        compensation[row.work_order] += row.earned
    columns = [
        {"label":_("Work Order"),"fieldname":"name","fieldtype":"Link","options":"Installation Work Order","width":155},
        {"label":_("Customer"),"fieldname":"customer","fieldtype":"Link","options":"Customer","width":165},
        {"label":_("Revenue Coverage"),"fieldname":"coverage","fieldtype":"Data","width":250},
    ]
    for field, label, kind in (
        ("income","Invoiced Installation Revenue","Currency"),("material","Posted Material Cost","Currency"),
        ("hours","Approved Hours","Float"),("labor","Recorded Time Cost","Currency"),
        ("compensation","Estimated Crew Compensation","Currency"),
        ("paid_expenses","Paid Installation Expenses","Currency"),("direct","Recorded Direct Cost","Currency"),
        ("margin","Recorded Contribution Before Overheads","Currency"),
    ):
        columns.append({"label":_(label),"fieldname":field,"fieldtype":kind,"width":175})
    for row in orders:
        name = row.name
        row.income,row.material,row.hours,row.labor,row.compensation = (
            income[name],materials[name],hours[name],labor[name],compensation[name])
        row.paid_expenses = disbursements[name]
        row.direct = row.material + row.labor + row.compensation + row.paid_expenses
        row.coverage = _("Bundle revenue allocation required") if row.sales_order else _("Linked invoice lines")
        row.margin = None if row.sales_order else row.income - row.direct
    return columns, orders, _("Direct-cost review only. Payroll reconciliation, unlinked expenses and overhead are excluded.")
