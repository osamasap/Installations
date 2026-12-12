import frappe
from frappe import _
from frappe.utils import get_time


def set_order_costing(work):
    if work.sales_order:
        work.company = frappe.db.get_value("Sales Order", work.sales_order, "company")
    if not work.company:
        work.company = (
            frappe.defaults.get_user_default("Company")
            or frappe.db.get_single_value("Global Defaults", "default_company")
        )
    if not work.cost_center and work.company:
        work.cost_center = frappe.db.get_value("Company", work.company, "cost_center")
    if work.cost_center and frappe.db.get_value(
        "Cost Center", work.cost_center, "company"
    ) != work.company:
        frappe.throw(_("The cost center must belong to the work order company."))
    if work.scheduled_start_time and work.scheduled_end_time and (
        get_time(work.scheduled_start_time) >= get_time(work.scheduled_end_time)
    ):
        frappe.throw(_("Scheduled end time must be after start time."))


def validate_timesheet(doc, method=None):
    for row in doc.time_logs:
        name = row.get("custom_installation_work_order")
        if not name:
            continue
        work = frappe.get_doc("Installation Work Order", name)
        if work.status == "Cancelled" or (work.company and work.company != doc.company):
            frappe.throw(_("The time entry must match an active work order in the same company."))
        from installations.installations.doctype.installation_work_order.installation_work_order import (
            team_employee_ids,
        )

        if not doc.employee or doc.employee not in team_employee_ids(work):
            frappe.throw(_("The employee must be assigned to the installation crew."))
        if row.hours <= 0 or row.base_costing_rate <= 0:
            frappe.throw(_("Enter approved hours and a positive costing rate for installation time."))


def set_service_center(doc, method=None):
    name = doc.get("custom_installation_work_order")
    if not name:
        return
    work = frappe.get_doc("Installation Work Order", name)
    if work.company and doc.company != work.company:
        frappe.throw(_("The invoice company must match the installation work order."))
    if doc.get("is_return"):
        return
    default_income = frappe.db.get_value("Company", doc.company, "default_income_account")
    default_cost_center = work.cost_center or frappe.db.get_value(
        "Company", doc.company, "cost_center"
    )
    for row in doc.items:
        if (
            row.get("custom_installation_service_row")
            or row.item_code == work.service_item
            or (
                not work.sales_order
                and not frappe.db.get_value("Item", row.item_code, "is_stock_item")
            )
        ):
            if default_cost_center:
                row.cost_center = default_cost_center
            if not row.income_account and default_income:
                row.income_account = default_income
