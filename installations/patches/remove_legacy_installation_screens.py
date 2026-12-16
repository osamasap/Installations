"""Remove legacy Installations screens on update.

The clean app ships only the native Work Orders / Schedule / Reports /
Dashboard pages and no Workspace. Older installs may still carry
pre-clean Page or Workspace records; delete them so an updated site
converges with a fresh GitHub install. The Installation Work Order
DocType and its form are the current cycle and are never touched.
"""

import frappe


LEGACY_PAGES = [
    "installation-work-order",
    "installation-work-orders",
    "installation-schedule",
    "installation-reports",
    "installation-dashboard",
    "installation-warehouse",
    "installation-treasury",
    "installation-studio",
    "installation-native-work-orders",
    "installation-native-dashboard",
    "installation-native-reports",
]

LEGACY_WORKSPACES = [
    "Installations",
    "Installation",
]


def execute():
    for name in LEGACY_PAGES:
        if frappe.db.exists("Page", name):
            frappe.delete_doc("Page", name, ignore_missing=True, force=True)
    for name in LEGACY_WORKSPACES:
        if frappe.db.exists("Workspace", name):
            frappe.delete_doc(
                "Workspace", name, ignore_missing=True, force=True
            )
    frappe.clear_cache()
