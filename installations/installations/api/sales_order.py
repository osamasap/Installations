import frappe

from installations.installations.api.invoice import _customer_phone_and_address


INSTALLATION_SERVICE_ITEM = "Ser_001"
INSTALLATION_BUNDLES = {"\u062a\u0643\u064a\u064a\u0641 \u0647\u0627\u064a\u0631 1.5 \u062d\u0635\u0627\u0646"}


def create_work_order(doc, method=None):
    has_installation_service = any(
        item.item_code == INSTALLATION_SERVICE_ITEM for item in doc.items
    )
    has_installation_bundle = any(
        row.parent_item in INSTALLATION_BUNDLES for row in doc.get("packed_items", [])
    )
    if doc.docstatus != 1 or not (has_installation_service or has_installation_bundle):
        return

    # Serialize retries for the same source document.
    frappe.db.get_value("Sales Order", doc.name, "name", for_update=True)
    if frappe.db.exists("Installation Work Order", {"sales_order": doc.name}):
        return

    phone, address, location = _customer_phone_and_address(doc.customer)
    frappe.get_doc({
        "doctype": "Installation Work Order",
        "customer": doc.customer,
        "sales_order": doc.name,
        "service_item": INSTALLATION_SERVICE_ITEM,
        "status": "Open",
        "customer_phone": doc.contact_mobile or phone,
        "customer_address": doc.shipping_address or doc.address_display or address,
        "location": location,
        "sales_items": sales_items(doc),
        "bundle_components": [
            {
                "bundle_item": row.parent_item,
                "item_code": row.item_code,
                "qty": row.qty,
                "uom": row.uom,
                "sales_order_item": row.parent_detail_docname,
            }
            for row in doc.get("packed_items", [])
        ],
    }).insert(ignore_permissions=True)


def cancel_work_orders(doc, method=None):
    """Sales Order on_cancel: cancel its Work Order(s) — but only while
    they are still Open or Assigned. A Work Order already In Progress,
    Done - Pending Approval or Closed keeps running (its work and
    custody must be resolved on its own); external/manual Work Orders
    are never touched (they have no Sales Order).
    """
    names = frappe.get_all(
        "Installation Work Order",
        filters={"sales_order": doc.name, "status": ["in", ["Open", "Assigned"]]},
        pluck="name",
    )
    for name in names:
        wo = frappe.get_doc("Installation Work Order", name)
        wo.status = "Cancelled"
        wo.save(ignore_permissions=True)


def sales_items(order):
    return [
        {
            "item_code": row.item_code,
            "item_name": row.item_name,
            "description": row.description,
            "qty": row.qty,
            "uom": row.uom,
            "warehouse": row.warehouse,
            "sales_order_item": row.name,
        }
        for row in order.items
    ]
