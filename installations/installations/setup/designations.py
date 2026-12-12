"""Installations designation choices created with the app.

The owner approved four Designation records created with the app so the
administrator has ready choices to map on the Company Installations tab
(Technician / Driver / Assistant Designation). These Arabic values are
master-data names, not UI strings. Assignment eligibility follows the
administrator's mapping, never these names directly; the records grant
no login or Desk permission by themselves.
"""

import frappe


INSTALLATION_SUPERVISOR_DESIGNATION = "مشرف تركيبات"
INSTALLATION_TECHNICIAN_DESIGNATION = "فني تركيبات"
INSTALLATION_ASSISTANT_DESIGNATION = "مساعد تركيبات"
INSTALLATION_DRIVER_DESIGNATION = "سائق تركيبات"

INSTALLATION_DESIGNATIONS = (
    INSTALLATION_SUPERVISOR_DESIGNATION,
    INSTALLATION_TECHNICIAN_DESIGNATION,
    INSTALLATION_ASSISTANT_DESIGNATION,
    INSTALLATION_DRIVER_DESIGNATION,
)

def ensure_installation_designations():
    """Create the four Designation choice records if they are missing.

    This is intentionally idempotent and structure/master-data only: it
    never creates employees, users, accounts, or Company values.  It is
    wired to both ``after_sync`` (fresh install, after fixtures) and
    ``after_migrate`` (existing sites/upgrades).
    """

    if not frappe.db.exists("DocType", "Designation"):
        return {"created": [], "existing": []}

    created = []
    existing = []
    for designation in INSTALLATION_DESIGNATIONS:
        if frappe.db.exists("Designation", designation):
            existing.append(designation)
            continue
        frappe.get_doc(
            {
                "doctype": "Designation",
                "designation_name": designation,
            }
        ).insert(ignore_permissions=True)
        created.append(designation)

    return {"created": created, "existing": existing}
