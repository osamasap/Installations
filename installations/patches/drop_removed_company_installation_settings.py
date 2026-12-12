"""Drop database remnants of removed Company installation settings.

Deleting a Custom Field or child DocType leaves its column/table behind
in Frappe. Drop those remnants explicitly so an updated install has the
same Company schema as a fresh install: only the Default Technicians
Collections Account field remains.
"""

import frappe


OBSOLETE_COMPANY_COLUMNS = [
    "custom_installations_regular_price_list",
    "custom_installations_commercial_price_list",
    "custom_installations_default_service_item",
    "custom_installations_service_item_group",
]

OBSOLETE_CHILD_TABLES = [
    "tabInstallation Commercial Customer Group",
    "tabInstallation Report Suggestion",
]


def execute():
    for column in OBSOLETE_COMPANY_COLUMNS:
        if frappe.db.has_column("Company", column):
            frappe.db.sql_ddl(
                "ALTER TABLE `tabCompany` DROP COLUMN `{0}`".format(column)
            )
    for table in OBSOLETE_CHILD_TABLES:
        frappe.db.sql_ddl("DROP TABLE IF EXISTS `{0}`".format(table))
    frappe.clear_cache(doctype="Company")
