import frappe
from frappe.utils import flt

from installations.installations.api.customer_contact import (
	_customer_mobiles,
	_customer_phone_and_address,
)


# Automatic Work Order rule: a Sales Order creates a Work Order
# automatically when it contains a product bundle (one or more) AND the
# customer's group is the Consumer Customer Group the administrator
# chose on the Company Installations tab. Other groups never
# auto-create (manual creation still works), and while the setting is
# empty nothing auto-creates. Services alone never auto-create. Service
# lines are the Sales Order's standard non-stock item lines; no item,
# group or price-list name is hardcoded.
def _bundle_parent_items(doc):
    return {row.parent_item for row in doc.get("packed_items", [])}


def _is_service_row(row, bundle_parents=()):
    return row.item_code not in bundle_parents and not frappe.db.get_value(
        "Item", row.item_code, "is_stock_item"
    )


def _service_item_for(doc):
    """The Work Order's service item: the first non-stock, non-bundle
    item sold on the Sales Order, if any."""
    bundle_parents = _bundle_parent_items(doc)
    for row in doc.items:
        if _is_service_row(row, bundle_parents):
            return row.item_code
    return None


def _service_rows_for(doc):
    """Non-stock, non-bundle service lines as read-only rows."""
    bundle_parents = _bundle_parent_items(doc)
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
        if _is_service_row(row, bundle_parents)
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


def amount_to_collect_for(doc):
    """Amount still to collect on a Sales Order at Work Order creation.

    The Sales Order grand total minus any advance already paid against
    it, never below zero (Osama, 2026-12-13: the Work Order carries
    the amount required to be collected from its Sales Order). This is
    a creation-time snapshot: later payments settle through invoices
    and collections, and a manager may edit the target on the Work
    Order without it being overwritten.
    """
    return max(flt(doc.grand_total) - flt(doc.get("advance_paid")), 0)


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
    cust_m1, cust_m2 = _customer_mobiles(doc.customer)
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
        # Carry the amount required to be collected from the Sales
        # Order (grand total minus advance paid) so the banner shows
        # it before any invoice exists.
        "collection_target_set": 1,
        "collection_target": amount_to_collect_for(doc),
        "service_item": _service_item_for(doc),
        "status": "Open",
        "scheduled_date": scheduled_date,
        "customer_phone": cust_m1 or cust_m2 or doc.contact_mobile or phone,
        "customer_phone_2": cust_m2 if cust_m1 else "",
        # Free Sales Order notes, snapshot at Work Order creation and
        # shown read-only in the Work Order summary card. Later Sales
        # Order edits do not overwrite the Work Order copy.
        "sales_order_notes": doc.get("custom_sales_order_notes") or "",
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
    # Automatic trigger: a bundle (one or more) in the Sales Order for a
    # customer in the configured Consumer Customer Group.
    # packed_items is only populated for Product Bundle lines, so a
    # non-empty packed_items means the order contains a bundle.
    # Services alone never trigger — they are created manually.
    if doc.docstatus != 1 or not doc.get("packed_items"):
        return

    from installations.installations.setup import config

    consumer_group = config.consumer_customer_group(doc.company)
    if not consumer_group:
        return
    # The Customer's current group is authoritative; a copied/stale
    # customer_group value on the order must not trigger creation.
    customer_group = frappe.db.get_value(
        "Customer", doc.customer, "customer_group"
    ) or doc.get("customer_group")
    if customer_group != consumer_group:
        return

    # Serialize retries for the same source document.
    frappe.db.get_value("Sales Order", doc.name, "name", for_update=True)
    if frappe.db.exists("Installation Work Order", {"sales_order": doc.name}):
        return

    frappe.get_doc(_build_work_order_doc(doc)).insert(ignore_permissions=True)


def _require_manager():
    """Manual creation from a Sales Order is manager/supervisor only."""
    user = frappe.session.user
    if user == "Administrator" or {"System Manager", "Installation Manager"} & set(
        frappe.get_roles(user)
    ):
        return
    frappe.throw(
        frappe._("Only a manager or supervisor can create a work order from a sales order."),
        frappe.PermissionError,
    )


@frappe.whitelist()
def get_sales_orders_without_work_order(search=None, limit=20):
    """Submitted Sales Orders with no Work Order yet, for the manual
    «From Sales Order» picker. Any customer group and any contents:
    this covers exactly the orders the automatic trigger skipped
    (commercial group, no bundle, consumer group not configured)."""
    _require_manager()
    limit = min(max(int(limit or 20), 1), 50)
    conditions = ["so.docstatus = 1"]
    params = {"limit": limit}
    query = (search or "").strip()
    if query:
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        conditions.append(
            "(so.name LIKE %(query)s OR so.customer LIKE %(query)s"
            " OR so.customer_name LIKE %(query)s)"
        )
        params["query"] = "%" + escaped + "%"
    return frappe.db.sql(
        """
        SELECT so.name, so.customer, so.customer_name, so.company,
               so.grand_total, so.currency, so.delivery_date,
               so.transaction_date
        FROM `tabSales Order` so
        WHERE {conditions}
          AND NOT EXISTS (
              SELECT 1 FROM `tabInstallation Work Order` wo
              WHERE wo.sales_order = so.name
          )
        ORDER BY so.transaction_date DESC, so.creation DESC
        LIMIT %(limit)s
        """.format(conditions=" AND ".join(conditions)),
        params,
        as_dict=True,
    )


@frappe.whitelist()
def create_work_order_manually(sales_order):
    """Manually create a Work Order for a Sales Order.

    Used for any order the automatic trigger skipped: a manager
    explicitly asks for a Work Order even though no automatic one was
    created. The Sales Order must be submitted and must not already
    have a Work Order. Unlike the automatic trigger, this does not
    require a bundle — the manager's explicit request is the intent.
    Uses the exact same builder as automatic creation, so every
    pulled field matches the automatic path.
    """
    _require_manager()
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
