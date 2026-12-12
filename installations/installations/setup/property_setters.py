"""Property Setters shipped by Installations.

Standard ERPNext fields whose presentation is part of the clean product
design are adjusted through Property Setters, ensured idempotently after
install/sync/migrate. No manual Customize Form step is ever required:
a fresh install from the repository gets the same screens, and an app
update repairs the presentation on existing installs.
"""

import frappe


# (doc_type, field_name, property, value, property_type)
PROPERTY_SETTERS = [
    # Customer quick entry: Customer Name, Mobile 1 (required), Mobile 2,
    # then Customer Group early in the dialog. Customer Group is a
    # standard field sitting after a column break and is neither required
    # nor quick-entry by default, so it never appeared when creating a
    # customer quickly. (Customer Type is required by ERPNext and shows
    # between Mobile 2 and Customer Group; that order is ERPNext's.)
    ("Customer", "customer_group", "allow_in_quick_entry", "1", "Check"),
]


def ensure_property_setters():
    """Create or repair shipped Property Setters; idempotent."""
    changed = []
    for doc_type, field_name, prop, value, property_type in PROPERTY_SETTERS:
        name = frappe.db.get_value(
            "Property Setter",
            {"doc_type": doc_type, "field_name": field_name, "property": prop},
            "name",
        )
        if name:
            current = frappe.db.get_value("Property Setter", name, "value")
            if current != value:
                frappe.db.set_value(
                    "Property Setter", name, "value", value,
                    update_modified=False,
                )
                changed.append(name)
            continue
        doc = frappe.get_doc({
            "doctype": "Property Setter",
            "doc_type": doc_type,
            "doctype_or_field": "DocField",
            "field_name": field_name,
            "property": prop,
            "property_type": property_type,
            "value": value,
            "module": "Installations",
        })
        doc.insert(ignore_permissions=True)
        changed.append(doc.name)
    if changed:
        frappe.clear_cache()
    return changed
