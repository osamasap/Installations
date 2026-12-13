"""Additive permissions for Installations roles.

A partial Custom DocPerm fixture is dangerous on a fresh site: as soon
as any Custom DocPerm exists for a DocType, Frappe uses only those rows,
so a fixture containing just the two installation roles would strip the
standard Accounts permissions. Instead, ``add_permission`` first copies
the standard permissions and then adds the installation roles.

Pure technicians/drivers are read-only outside their assigned Work
Orders: they receive no read/export permission on Customer, Sales
Order, Sales Invoice, Employee or Item. The only external lookup they
keep is enabled Modes of Payment, needed inside the collection entry;
the server guard still prevents navigating to that DocType. Existing
sites are cleaned on every sync/migrate.
"""

import frappe
from frappe.permissions import add_permission, update_permission_property


READ_EXPORT = {
    "Installation Manager": [
        "Customer", "Sales Order", "Sales Invoice", "Payment Entry",
        "Journal Entry", "Employee", "Item", "Mode of Payment",
    ],
}

TECHNICIAN_READ_ONLY = ["Mode of Payment"]
TECHNICIAN_REMOVED = [
    "Customer", "Sales Order", "Sales Invoice", "Employee", "Item",
    "Payment Entry", "Journal Entry", "Company", "Account",
    "Cost Center", "Warehouse", "Contact", "Address",
]


def ensure_permissions():
    for role, doctypes in READ_EXPORT.items():
        if not frappe.db.exists("Role", role):
            continue
        for doctype in doctypes:
            if not frappe.db.exists("DocType", doctype):
                continue
            add_permission(doctype, role, 0, "read")
            update_permission_property(doctype, role, 0, "export", 1)

    if frappe.db.exists("Role", "Installation Technician"):
        for doctype in TECHNICIAN_READ_ONLY:
            if not frappe.db.exists("DocType", doctype):
                continue
            add_permission(doctype, "Installation Technician", 0, "read")
            update_permission_property(
                doctype, "Installation Technician", 0, "export", 0
            )
        # Remove grants shipped by earlier versions. Other roles'
        # copied Custom DocPerm rows stay untouched, so manager and
        # accounts access does not change.
        for doctype in TECHNICIAN_REMOVED:
            for name in frappe.get_all(
                "Custom DocPerm",
                filters={"parent": doctype, "role": "Installation Technician"},
                pluck="name",
            ):
                frappe.delete_doc(
                    "Custom DocPerm", name, ignore_permissions=True, force=True
                )
    frappe.clear_cache()
