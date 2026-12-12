"""Remove Company installation settings deleted from the clean app.

The Default Technicians Collections Account is the only field the app
adds to Company. These six former settings, and their two child
DocTypes, are removed on update so existing installs converge with a
fresh GitHub install without manual cleanup.
"""

import frappe


OBSOLETE_COMPANY_FIELDS = [
    "custom_installations_commercial_customer_groups",
    "custom_installations_regular_price_list",
    "custom_installations_commercial_price_list",
    "custom_installations_default_service_item",
    "custom_installations_service_item_group",
    "custom_installations_report_suggestions",
]

OBSOLETE_CHILD_DOCTYPES = [
    "Installation Commercial Customer Group",
    "Installation Report Suggestion",
]


def execute():
    for fieldname in OBSOLETE_COMPANY_FIELDS:
        frappe.delete_doc(
            "Custom Field",
            "Company-{0}".format(fieldname),
            ignore_missing=True,
            force=True,
        )
    for doctype in OBSOLETE_CHILD_DOCTYPES:
        frappe.delete_doc("DocType", doctype, ignore_missing=True, force=True)
    frappe.clear_cache(doctype="Company")
