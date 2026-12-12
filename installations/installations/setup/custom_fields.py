"""Canonical Custom Fields shipped by Installations.

The same definitions are exported to ``fixtures/custom_field.json`` for a
fresh install and ensured idempotently after sync/migrate. Existing fields
are never overwritten except the Company Installations-tab labels, whose
wording is part of the clean product.
"""

import frappe


def _field(dt, fieldname, label, fieldtype, insert_after, **kwargs):
    definition = {
        "dt": dt,
        "fieldname": fieldname,
        "label": label,
        "fieldtype": fieldtype,
        "insert_after": insert_after,
        "module": "Installations",
    }
    definition.update(kwargs)
    return definition


CUSTOM_FIELDS = [
    # Company: an Installations tab (after the standard Dashboard tab)
    # holding every app setting. The administrator chooses every value;
    # Installations never creates or assumes a group, designation, or
    # account. The Accounts tab carries no app-added fields.
    _field(
        "Company", "custom_installations_tab",
        "Installations", "Tab Break", "dashboard_tab",
    ),
    _field(
        "Company", "custom_installations_consumer_customer_group",
        "Consumer Customer Group", "Link", "custom_installations_tab",
        options="Customer Group",
        description="Only Sales Orders for customers in this group create a work order automatically when they contain a product bundle. Leave empty to disable automatic creation.",
    ),
    _field(
        "Company", "custom_installations_technician_designation",
        "Technician Designation", "Link",
        "custom_installations_consumer_customer_group",
        options="Designation",
        description="Employees with this designation can be assigned as technicians and can collect.",
    ),
    _field(
        "Company", "custom_installations_driver_designation",
        "Driver Designation", "Link",
        "custom_installations_technician_designation",
        options="Designation",
        description="Employees with this designation can be assigned as drivers and can collect.",
    ),
    _field(
        "Company", "custom_installations_assistant_designation",
        "Assistant Designation", "Link",
        "custom_installations_driver_designation",
        options="Designation",
        description="Employees with this designation can be assigned as assistants.",
    ),
    _field(
        "Company", "custom_default_technicians_collections_account",
        "Default Technicians Collections Account", "Link",
        "custom_installations_assistant_designation",
        options="Account",
        description="Shared account for technicians' cash collections. Cash collected on a work order is debited here with the collecting employee as party.",
    ),
    # Customer contact numbers used by sales and work-order screens.
    # Anchored after Customer Name so both mobiles are typed on the first
    # (Details/basic info) screen at creation. Do NOT anchor after the
    # standard ``mobile_no``: it lives in the hidden "Primary Address and
    # Contact" section of the Address & Contact tab, which hid these
    # fields while validation still required Mobile 1.
    _field("Customer", "custom_mobile_1", "Mobile 1", "Data", "customer_name",
           reqd=1, allow_in_quick_entry=1),
    _field("Customer", "custom_mobile_2", "Mobile 2", "Data", "custom_mobile_1",
           allow_in_quick_entry=1),
    _field("Quotation", "custom_customer_mobile", "Customer Mobile", "Data", "contact_mobile", read_only=1),
    _field("Quotation", "custom_customer_mobile_2", "Customer Mobile 2", "Data", "custom_customer_mobile", read_only=1),
    # Sales Order header order is Customer -> Customer Mobile ->
    # Location -> Notes, so the salesperson sees the number directly
    # above the location they paste. The visible mobile is Mobile 1,
    # falling back to Mobile 2; Mobile 2 itself stays stored (hidden)
    # for the Work Order's second phone.
    _field("Sales Order", "custom_customer_mobile", "Customer Mobile", "Data", "customer", read_only=1),
    _field("Sales Order", "installation_location", "Location", "Data", "custom_customer_mobile",
           description="Paste the Google Maps link the customer sent"),
    _field("Sales Order", "custom_sales_order_notes", "Notes", "Small Text", "installation_location",
           description="Free notes carried to the installation work order summary."),
    _field("Sales Order", "custom_customer_mobile_2", "Customer Mobile 2", "Data", "custom_sales_order_notes", read_only=1, hidden=1),
    # Sales identity. Values are data (employee/branch names); labels are
    # English source strings translated through ar.csv.
    _field("Quotation", "custom_seller", "Seller", "Data", "sales_team", read_only=1),
    _field("Quotation", "custom_branch", "Branch", "Data", "custom_seller", read_only=1),
    _field("Sales Order", "custom_seller", "Seller", "Data", "sales_team", read_only=1),
    _field("Sales Order", "custom_branch", "Branch", "Data", "custom_seller", read_only=1),
    _field("Quotation", "customer_type", "Customer Type", "Select", "customer_group",
           options="\nRegular\nCommercial", default="Regular", translatable=1),
    _field("Sales Invoice", "customer_type", "Customer Type", "Select", "customer_group",
           options="\nRegular\nCommercial", default="Regular", translatable=1),
    # Work-order links and service/bundle row markers.
    _field("Sales Invoice", "custom_installation_work_order", "Installation Work Order", "Link",
           "customer", options="Installation Work Order", read_only=1, no_copy=1),
    _field("Sales Invoice Item", "custom_installation_service_row", "Installation Service Row", "Data",
           "item_code", hidden=1, read_only=1, no_copy=1),
    _field("Quotation Item", "custom_bundle_parent", "Bundle Parent", "Data",
           "item_code", hidden=1, read_only=1, no_copy=1),
    _field("Sales Invoice Item", "custom_bundle_parent", "Bundle Parent", "Data",
           "item_code", hidden=1, read_only=1, no_copy=1),
    _field("Timesheet Detail", "custom_installation_work_order", "Installation Work Order", "Link",
           "project", options="Installation Work Order", read_only=1, no_copy=1),
    # Restricted mobile push registration data.
    _field("Employee", "custom_installations_fcm_token", "Installations FCM Token", "Data",
           "user_id", hidden=1, permlevel=2, no_copy=1,
           description="Restricted mobile push registration data for Installations. Never expose another employee token."),
    _field("Employee", "custom_installations_fcm_platform", "Installations FCM Platform", "Data",
           "custom_installations_fcm_token", hidden=1, permlevel=2, no_copy=1,
           description="Restricted mobile push registration data for Installations. Never expose another employee token."),
]


def ensure_custom_fields():
    """Create missing shipped fields; never delete or rewrite administrator data."""
    created = []
    for definition in CUSTOM_FIELDS:
        name = "{0}-{1}".format(definition["dt"], definition["fieldname"])
        if frappe.db.exists("Custom Field", name):
            if definition["dt"] == "Company":
                frappe.db.set_value(
                    "Custom Field", name,
                    {"label": definition["label"], "description": definition.get("description")},
                    update_modified=False,
                )
            # Structural placement is product design, not administrator
            # data: keep shipped fields where the design puts them, so an
            # app update repairs placement on existing installs too (e.g.
            # Customer mobiles anchored in a hidden section).
            structural = {}
            for key in ("insert_after", "reqd", "hidden", "allow_in_quick_entry", "read_only"):
                if key in definition:
                    structural[key] = definition[key]
            if structural:
                current = frappe.db.get_value(
                    "Custom Field", name, list(structural), as_dict=True
                ) or {}
                if any(current.get(k) != v for k, v in structural.items()):
                    doc = frappe.get_doc("Custom Field", name)
                    doc.update(structural)
                    doc.save(ignore_permissions=True)
                    created.append(name)
            continue
        doc = frappe.get_doc(dict(doctype="Custom Field", **definition))
        doc.insert(ignore_permissions=True)
        created.append(name)
    if created:
        frappe.clear_cache()
    return created
