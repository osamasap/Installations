"""Employee/Designation assignment rules for the clean Installations app.

Native screens and Work Order validation use these rules. It never
returns FCM tokens or unrelated HR fields.
"""

import json

import frappe
from frappe import _

from installations.installations.setup import config

SLOT_LABELS = {
    "technician": "Technician Designation",
    "driver": "Driver Designation",
    "assistant": "Assistant Designation",
}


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

    Rules are server-authoritative: the designation the administrator
    mapped to the slot on the Company Installations tab, Active status,
    and the Work Order company.  Already-selected employees are
    excluded, except the current cell value remains available.
    """

    _require_assignment_manager()
    slot = (slot or "").strip().lower()
    if slot not in SLOT_LABELS:
        frappe.throw(_("Unknown installation assignment slot."))
    if not company or not frappe.db.exists("Company", company):
        frappe.throw(_("A valid company is required for assignment candidates."))
    designation = config.mapped_designation(company, slot)
    if not designation:
        frappe.throw(
            _(
                "Choose the {0} on the Company Installations "
                "tab before assigning employees."
            ).format(_(SLOT_LABELS[slot]))
        )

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
    if slot not in SLOT_LABELS:
        frappe.throw(_("Unknown installation assignment slot."))
    designation = config.mapped_designation(company, slot)
    if not designation:
        frappe.throw(
            _(
                "Choose the {0} on the Company Installations "
                "tab before assigning employees."
            ).format(_(SLOT_LABELS[slot]))
        )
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


def employee_can_collect(employee, company=None):
    """Technicians and drivers may collect; assistants/supervisors may not.

    Eligibility follows the designation mapping of the Work Order
    company (the employee's own company when none is given).
    """

    if not employee:
        return False
    row = frappe.db.get_value(
        "Employee", employee, ["designation", "status", "company"], as_dict=True
    )
    if not row or row.status != "Active" or not row.designation:
        return False
    return row.designation in config.collector_designations(
        company or row.company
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
