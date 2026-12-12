"""Employee/Designation assignment rules for the clean Installations app.

This module is additive during migration: native screens will use it for
assignment candidates, while legacy Team Member flows remain authoritative
until cutover.  It never returns FCM tokens or unrelated HR fields.
"""

import json

import frappe
from frappe import _

from installations.installations.setup.designations import (
    COLLECTOR_DESIGNATIONS,
    SLOT_DESIGNATIONS,
)


ASSIGNMENT_MANAGER_ROLES = frozenset(("System Manager", "Installation Manager"))


def _require_assignment_manager():
    if frappe.session.user == "Administrator":
        return
    if not ASSIGNMENT_MANAGER_ROLES.intersection(frappe.get_roles()):
        frappe.throw(
            _("Only an installation manager can list assignment candidates."),
            frappe.PermissionError,
        )


def _parse_exclusions(exclude):
    if not exclude:
        return set()
    if isinstance(exclude, str):
        try:
            exclude = json.loads(exclude)
        except ValueError:
            exclude = [exclude]
    if isinstance(exclude, (list, tuple, set)):
        return {str(value) for value in exclude if value}
    return {str(exclude)}


@frappe.whitelist()
def get_assignment_candidates(slot, company, exclude=None, current=None):
    """Return active employees eligible for one assignment slot.

    Rules are server-authoritative: fixed designation for the slot, Active
    status, and the Work Order company.  Already-selected employees are
    excluded, except the current cell value remains available.
    """

    _require_assignment_manager()
    slot = (slot or "").strip().lower()
    designation = SLOT_DESIGNATIONS.get(slot)
    if not designation:
        frappe.throw(_("Unknown installation assignment slot."))
    if not company or not frappe.db.exists("Company", company):
        frappe.throw(_("A valid company is required for assignment candidates."))

    excluded = _parse_exclusions(exclude)
    if current:
        excluded.discard(current)

    filters = {
        "status": "Active",
        "company": company,
        "designation": designation,
    }
    if excluded:
        filters["name"] = ["not in", sorted(excluded)]

    return frappe.get_all(
        "Employee",
        filters=filters,
        fields=["name", "employee_name", "designation", "company", "status"],
        order_by="employee_name asc, name asc",
    )


def validate_assignment_employee(employee, slot, company):
    """Validate one employee for a slot/company; return the Employee row."""

    slot = (slot or "").strip().lower()
    designation = SLOT_DESIGNATIONS.get(slot)
    if not designation:
        frappe.throw(_("Unknown installation assignment slot."))
    row = frappe.db.get_value(
        "Employee",
        employee,
        ["name", "employee_name", "designation", "company", "status"],
        as_dict=True,
    )
    if not row:
        frappe.throw(_("The selected employee does not exist."))
    if row.status != "Active":
        frappe.throw(_("Only an active employee can be assigned."))
    if row.company != company:
        frappe.throw(_("The selected employee belongs to another company."))
    if row.designation != designation:
        frappe.throw(_("The selected employee is not eligible for this assignment slot."))
    return row


def employee_can_collect(employee):
    """Technicians and drivers may collect; assistants/supervisors may not."""

    if not employee:
        return False
    row = frappe.db.get_value(
        "Employee", employee, ["designation", "status"], as_dict=True
    )
    return bool(
        row
        and row.status == "Active"
        and row.designation in COLLECTOR_DESIGNATIONS
    )


@frappe.whitelist()
def get_my_employee():
    """Resolve the session User to exactly one Employee, without guessing."""

    employees = frappe.get_all(
        "Employee",
        filters={"user_id": frappe.session.user},
        fields=["name", "employee_name", "designation", "company", "status"],
        order_by="name asc",
    )
    if not employees:
        return None
    if len(employees) > 1:
        frappe.throw(
            _("More than one employee is linked to this user. Ask an administrator to fix the link.")
        )
    return employees[0]
