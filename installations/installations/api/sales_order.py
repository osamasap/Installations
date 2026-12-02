import frappe

from installations.installations.api.invoice import (
	_customer_mobiles,
	_customer_phone_and_address,
)


INSTALLATION_SERVICE_ITEM = "Ser_001"
INSTALLATION_BUNDLES = {"تكييف هاير 1.5 حصان", "تكييف كاريير 2 ونصف حصان"}

# Automatic Work Order rule (Osama, 2026-11-25): a Sales Order creates a
# Work Order automatically ONLY when it contains a product bundle (one or
# more) and the customer is not commercial. Services never auto-create —
# they are manual only (create_work_order_manually), because a service
# line alone does not mean an installation visit. INSTALLATION_BUNDLES
# and INSTALLATION_SERVICE_ITEM are still used by visit_summary.py for
# counting, and Ser_001 is the service-item fallback in
# _service_item_for below.
# Commercial customers never get an automatic Work Order from a Sales
# Order: their orders are delivered by the dealer/trader, not installed
# by our team. The Customer Group is the source of truth for customer
# type (Osama's choice, 2026-11-25): the group "Commercial" — or any
# group name containing "commercial" (case-insensitive) — skips auto-creation.
# A manager can still create one manually with create_work_order_manually
# when an exception is needed.
COMMERCIAL_GROUP_MARKERS = ("commercial", "تجاري")


def _is_commercial_customer_group(customer_group):
    group = (customer_group or "").strip().lower()
    return any(marker in group for marker in COMMERCIAL_GROUP_MARKERS)


def _service_item_for(doc):
    """The Work Order's service item: the first non-stock item in the
    Services group sold on the Sales Order, so billing charges what was
    actually sold (a maintenance order bills the maintenance service, not
    installation). Falls back to the installation service when the order
    has no service line (bundle-only order)."""
    for row in doc.items:
        item = frappe.db.get_value(
            "Item", row.item_code, ["item_group", "is_stock_item"], as_dict=True
        )
        if item and item.item_group == "Services" and not item.is_stock_item:
            return row.item_code
    return INSTALLATION_SERVICE_ITEM


def _service_rows_for(doc):
    """The Work Order's Services table rows from the Sales Order: the
    non-stock items in the Services group, as read-only rows (source
    "Sales Order"). Their rate is the Sales Order rate (manual price),
    so the price list never overwrites it on save."""
    rows = []
    for row in doc.items:
        item = frappe.db.get_value(
            "Item", row.item_code, ["item_group", "is_stock_item"], as_dict=True
        )
        if item and item.item_group == "Services" and not item.is_stock_item:
            rows.append(
                {
                    "service_item": row.item_code,
                    "qty": row.qty,
                    "unit_rate": row.rate,
                    "line_amount": row.amount,
                    "manual_price": 1,
                    "source": "Sales Order",
                }
            )
    return rows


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

    # Commercial customer (Customer Group "Commercial"): no automatic
    # Work Order. The dealer handles delivery; our team does not install.
    if _is_commercial_customer_group(doc.get("customer_group")):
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
