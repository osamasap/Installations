import frappe

from installations.installations.api.invoice import (
	_customer_mobiles,
	_customer_phone_and_address,
)


# Automatic Work Order rule: a Sales Order creates a Work Order
# automatically ONLY when it contains a product bundle (one or more) and
# the customer is not commercial. Services never auto-create. Commercial
# groups, the default service item and the service item group are Company
# settings chosen by the administrator; no product, group or price-list
# name is hardcoded here.
from installations.installations.setup import config as installations_config


def _is_commercial_customer_group(company, customer_group):
    return installations_config.is_commercial_customer_group(company, customer_group)


def _is_service_row(row, company):
    item = frappe.db.get_value(
        "Item", row.item_code, ["item_group", "is_stock_item"], as_dict=True
    )
    if not item or item.is_stock_item:
        return False
    return row.item_code == installations_config.default_service_item(company) or (
        bool(installations_config.service_item_group(company))
        and item.item_group == installations_config.service_item_group(company)
    )


def _service_item_for(doc):
    """The Work Order's service item: the first configured service item
    sold on the Sales Order, else the Company default service item."""
    for row in doc.items:
        if _is_service_row(row, doc.company):
            return row.item_code
    return installations_config.default_service_item(doc.company)


def _service_rows_for(doc):
    """Configured service lines from the Sales Order as read-only rows."""
    return [
        {
            "service_item": row.item_code,
            "qty": row.qty,
            "unit_rate": row.rate,
            "line_amount": row.amount,
            "manual_price": 1,
            "source": "Sales Order",
        }
        for row in doc.items
        if _is_service_row(row, doc.company)
    ]


def _so_location(doc):
    """The Work Order location from the Sales Order's Installation Location.

    The Sales Order field is a plain text field (Osama, 2026-11-27): the
    salesperson pastes the Google Maps link the customer sent (copy/paste,
    no map on the form). Parse it into coordinates and build the GeoJSON
    the Work Order's Location (Geolocation) field stores. Returns
    (geojson_or_None, raw_link). An unparseable link returns (None, raw)
    so the caller falls back to the customer address location.
    """
    raw = (doc.get("installation_location") or "").strip()
    if not raw:
        return None, ""
    try:
        from installations.installations.api.geocoding import (
            geolocation_geojson,
            parse_location_link,
        )
    except Exception:
        return None, raw
    coords = parse_location_link(raw)
    if not coords:
        return None, raw
    lat, lng = coords
    return geolocation_geojson(lat, lng), raw


def _build_work_order_doc(doc):
    """The Installation Work Order document for a Sales Order.

    Location (Osama, 2026-11-27): the Work Order takes its location from
    the Sales Order's Installation Location field (one text field under
    the Customer, not mandatory — the pasted Google Maps link the customer
    sent) when it parses to coordinates; otherwise it falls back to the
    customer's primary-address location (usually None, since a standard
    Address carries no Geolocation). The raw pasted link is also copied
    to the Work Order's Location link field, so the Work Order's own
    validate can re-resolve it and the technician can see it. A manually
    created Work Order (no Sales Order) gets its location typed on the
    Work Order form itself (Location / Location link fields).
    """
    phone, address, location = _customer_phone_and_address(doc.customer)
    _cust_m1, cust_m2 = _customer_mobiles(doc.customer)
    so_location, so_link = _so_location(doc)
    location = so_location or location
    # The scheduled date comes from the Sales Order (Osama, 2026-11-27):
    # the Work Order takes the Sales Order's delivery date as its
    # scheduled date. If the date is later changed on the Work Order
    # itself, the Work Order's date wins — the Sales Order date is only
    # the starting point, never an override.
    scheduled_date = doc.delivery_date or (
        doc.items[0].delivery_date if doc.items else None
    )
    return {
        "doctype": "Installation Work Order",
        "customer": doc.customer,
        "company": doc.company,
        "sales_order": doc.name,
        "service_item": _service_item_for(doc),
        "status": "Open",
        "scheduled_date": scheduled_date,
        "customer_phone": doc.custom_customer_mobile
        or doc.contact_mobile
        or phone,
        "customer_phone_2": doc.custom_customer_mobile_2 or cust_m2,
        "customer_address": doc.shipping_address or doc.address_display or address,
        "location": location,
        "location_link": so_link,
        "sales_items": sales_items(doc),
        "additional_services": _service_rows_for(doc),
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
    }


def create_work_order(doc, method=None):
    # Automatic trigger: a bundle (one or more) in the Sales Order.
    # packed_items is only populated for Product Bundle lines, so a
    # non-empty packed_items means the order contains a bundle.
    # Services alone never trigger — they are created manually.
    if doc.docstatus != 1 or not doc.get("packed_items"):
        return

    # Commercial customer (a group the administrator marked commercial
    # on the Company): no automatic
    # Work Order. The dealer handles delivery; our team does not install.
    if _is_commercial_customer_group(doc.company, doc.get("customer_group")):
        return

    # Serialize retries for the same source document.
    frappe.db.get_value("Sales Order", doc.name, "name", for_update=True)
    if frappe.db.exists("Installation Work Order", {"sales_order": doc.name}):
        return

    frappe.get_doc(_build_work_order_doc(doc)).insert(ignore_permissions=True)


@frappe.whitelist()
def create_work_order_manually(sales_order):
    """Manually create a Work Order for a Sales Order.

    Used for commercial-customer exceptions (and any order the automatic
    trigger skipped): a manager explicitly asks for a Work Order even
    though no automatic one was created. The Sales Order must be
    submitted and must not already have a Work Order. Unlike the
    automatic trigger, this does not require the installation service
    item or the bundle — the manager's explicit request is the intent.
    """
    doc = frappe.get_doc("Sales Order", sales_order)
    if doc.docstatus != 1:
        frappe.throw(frappe._("Submit the Sales Order before creating a work order."))
    frappe.db.get_value("Sales Order", doc.name, "name", for_update=True)
    if frappe.db.exists("Installation Work Order", {"sales_order": doc.name}):
        frappe.throw(
            frappe._("This Sales Order already has a work order.")
        )
    work_order = frappe.get_doc(_build_work_order_doc(doc))
    work_order.insert(ignore_permissions=False)
    return {"work_order": work_order.name}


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
