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


def ensure_public_asset_permissions():
    """Keep the public asset path readable by the web server.

    nginx serves /assets/installations/* straight from
    apps/installations/installations/public through a symlink, as a
    user outside the bench owner's group. If any directory on that
    path loses other-execute (a tar-based deploy extracting directory
    entries with mode 750 does exactly this), every Installations
    asset returns 404 and the native screens render as a white page,
    while Desk itself still loads. Standard Frappe/ERPNext app trees
    are 755; restore other-read/execute on the asset path only, on
    every sync/migrate, so installs and updates self-heal.
    """
    import os
    import stat

    try:
        package_path = frappe.get_app_path("installations")
    except Exception:
        return
    chain = [
        os.path.dirname(package_path),
        package_path,
        os.path.join(package_path, "public"),
    ]
    for path in chain:
        try:
            mode = os.stat(path).st_mode
            os.chmod(path, stat.S_IMODE(mode) | 0o055)
        except OSError:
            pass
    public_path = chain[-1]
    for root, dirs, files in os.walk(public_path):
        for name in dirs:
            try:
                path = os.path.join(root, name)
                mode = os.stat(path).st_mode
                os.chmod(path, stat.S_IMODE(mode) | 0o055)
            except OSError:
                pass
        for name in files:
            try:
                path = os.path.join(root, name)
                mode = os.stat(path).st_mode
                os.chmod(path, stat.S_IMODE(mode) | 0o044)
            except OSError:
                pass


def ensure_display_names():
    """Backfill plain-text name snapshots used in technician views.

    Execution Quantities, Collections and bundle/service rows show the
    employee/item NAME to pure field staff, never a clickable code.
    New rows fetch the name; this fills rows created before the name
    fields existed, on every sync/migrate.
    """
    updates = [
        (
            "Installation Execution Quantity", "employee_name",
            "employee", "Employee", "employee_name",
        ),
        (
            "Installation Work Order Collection", "collector_name",
            "collector", "Employee", "employee_name",
        ),
        (
            "Installation Bundle Component", "bundle_item_name",
            "bundle_item", "Item", "item_name",
        ),
        (
            "Installation Bundle Component", "item_name",
            "item_code", "Item", "item_name",
        ),
        (
            "Installation Additional Service", "service_item_name",
            "service_item", "Item", "item_name",
        ),
    ]
    for doctype, target, source, linked_doctype, linked_field in updates:
        if not frappe.db.table_exists(doctype):
            continue
        if not frappe.db.has_column(doctype, target):
            continue
        frappe.db.sql(
            f"""
            UPDATE `tab{doctype}` child
            JOIN `tab{linked_doctype}` linked ON linked.name = child.`{source}`
            SET child.`{target}` = linked.`{linked_field}`
            WHERE child.`{source}` IS NOT NULL AND child.`{source}` != ''
            """
        )


def ensure_structure():
    from installations.installations.setup.custom_fields import ensure_custom_fields
    from installations.installations.setup.designations import ensure_installation_designations
    from installations.installations.setup.permissions import ensure_permissions
    from installations.installations.setup.property_setters import ensure_property_setters

    ensure_public_asset_permissions()
    ensure_installation_designations()
    ensure_custom_fields()
    ensure_property_setters()
    ensure_workflow_actions()
    ensure_permissions()
    ensure_display_names()
