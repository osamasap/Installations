import frappe
from frappe import _
from frappe.utils import get_time

from installations.installations.doctype.installation_settings.installation_settings import get_installation_settings


def set_order_costing(work):
    if work.sales_order:
        work.installation_company = frappe.db.get_value("Sales Order", work.sales_order, "company")
    if not work.installation_company:
        work.installation_company = (frappe.defaults.get_user_default("Company")
            or frappe.db.get_single_value("Global Defaults", "default_company"))
    if not work.installation_cost_center and work.installation_company:
        settings = get_installation_settings(work.installation_company)
        work.installation_cost_center = (settings and settings.installation_cost_center) or frappe.db.get_value(
            "Cost Center", {"company":work.installation_company, "cost_center_name":"Installations",
                "is_group":0, "disabled":0}, "name")
    if work.installation_cost_center and frappe.db.get_value(
            "Cost Center", work.installation_cost_center, "company") != work.installation_company:
        frappe.throw(_("The installation cost center must belong to the work order company."))
    if work.scheduled_start_time and work.scheduled_end_time and (
            get_time(work.scheduled_start_time) >= get_time(work.scheduled_end_time)):
        frappe.throw(_("Scheduled end time must be after start time."))


def validate_timesheet(doc, method=None):
    for row in doc.time_logs:
        name = row.get("custom_installation_work_order")
        if not name:
            continue
        work = frappe.get_doc("Installation Work Order", name)
        if work.status == "Cancelled" or (work.installation_company and work.installation_company != doc.company):
            frappe.throw(_("The time entry must match an active work order in the same company."))
        from installations.installations.doctype.installation_work_order.installation_work_order import (
            team_assignments,
        )

        employees = {frappe.db.get_value("Installation Team Member", member.team_member, "employee")
                     for member in team_assignments(work)}
        if not doc.employee or doc.employee not in employees:
            frappe.throw(_("The employee must be assigned to the installation crew."))
        if row.hours <= 0 or row.base_costing_rate <= 0:
            frappe.throw(_("Enter approved hours and a positive costing rate for installation time."))


def set_consumption_center(doc, method=None):
    if doc.get("custom_installation_movement") != "Consumption" or not doc.get("custom_installation_work_order"):
        return
    work = frappe.get_doc("Installation Work Order", doc.custom_installation_work_order)
    if work.installation_company and doc.company != work.installation_company:
        frappe.throw(_("The stock entry company must match the installation work order."))
    settings = get_installation_settings(doc.company)
    for row in doc.items:
        if work.installation_cost_center:
            row.cost_center = work.installation_cost_center
        if settings and settings.parts_expense_account:
            row.expense_account = settings.parts_expense_account

def set_service_center(doc, method=None):
    name = doc.get("custom_installation_work_order")
    if not name:
        return
    work = frappe.get_doc("Installation Work Order", name)
    if work.installation_company and doc.company != work.installation_company:
        frappe.throw(_("The invoice company must match the installation work order."))
    if doc.get("is_return"):
        return
    settings = get_installation_settings(doc.company)
    for row in doc.items:
        if (row.get("custom_installation_service_row") or row.item_code == work.service_item
                or (not work.sales_order and not frappe.db.get_value("Item", row.item_code, "is_stock_item"))):
            if work.installation_cost_center:
                row.cost_center = work.installation_cost_center
            if settings and settings.service_income_account:
                row.income_account = settings.service_income_account
