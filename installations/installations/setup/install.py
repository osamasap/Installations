"""Install/sync hooks: structure only, idempotent, no master data.

Installations depends on ERPNext DocTypes (Company, Customer, Sales Order,
Employee, accounts), so a Frappe-only install is unsupported. Setup creates
only app structure: designation choices, shipped Custom Fields, workflow
action masters and additive permissions. It never creates accounts,
companies, items, price lists or employees.
"""

import frappe
from frappe import _


WORKFLOW_ACTIONS = [
    "Assign", "Start Work", "Finish Work", "Return Work",
    "Close", "Cancel", "Reopen",
]


def after_install():
    installed = set(frappe.get_installed_apps())
    if "erpnext" not in installed:
        frappe.throw(_(
            "Installations requires ERPNext. Install ERPNext first, then install Installations."
        ))
    ensure_structure()


def ensure_workflow_actions():
    for action in WORKFLOW_ACTIONS:
        if not frappe.db.exists("Workflow Action Master", action):
            frappe.get_doc({
                "doctype": "Workflow Action Master",
                "workflow_action_name": action,
            }).insert(ignore_permissions=True)


def ensure_structure():
    from installations.installations.setup.custom_fields import ensure_custom_fields
    from installations.installations.setup.designations import ensure_installation_designations
    from installations.installations.setup.permissions import ensure_permissions
    from installations.installations.setup.property_setters import ensure_property_setters

    ensure_installation_designations()
    ensure_custom_fields()
    ensure_property_setters()
    ensure_workflow_actions()
    ensure_permissions()
