"""Additive permissions for Installations roles.

A partial Custom DocPerm fixture is dangerous on a fresh site: as soon as
any Custom DocPerm exists for a DocType, Frappe uses only those rows, so a
fixture containing just the two installation roles would strip the standard
Accounts permissions. Instead, ``add_permission`` first copies the standard
permissions and then adds the installation roles.
"""

import frappe
from frappe.permissions import add_permission, update_permission_property


# Read/export access the installation roles need on standard ERPNext
# DocTypes. Write access stays with the standard owners of each document.
READ_EXPORT = {
    "Installation Manager": [
        "Customer", "Sales Order", "Sales Invoice", "Payment Entry",
        "Journal Entry", "Employee", "Item", "Mode of Payment",
    ],
    "Installation Technician": [
        "Customer", "Sales Order", "Sales Invoice", "Employee", "Item",
        "Mode of Payment",
    ],
}


def ensure_permissions():
    for role, doctypes in READ_EXPORT.items():
        if not frappe.db.exists("Role", role):
            continue
        for doctype in doctypes:
            if not frappe.db.exists("DocType", doctype):
                continue
            add_permission(doctype, role, 0, "read")
            update_permission_property(doctype, role, 0, "export", 1)
    frappe.clear_cache()
