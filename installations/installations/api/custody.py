from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import flt


MOVEMENTS = {
    "Custody Issue": ("Material Transfer", "t_warehouse", 1),
    "Custody Return": ("Material Transfer", "s_warehouse", -1),
    "Consumption": ("Material Issue", "s_warehouse", -1),
}


def get_balance(work_order, exclude=None, for_update=False):
    balance = defaultdict(float)
    entries = frappe.qb.DocType("Stock Entry")
    items = frappe.qb.DocType("Stock Entry Detail")
    query = (
        frappe.qb.from_(entries).inner_join(items).on(items.parent == entries.name)
        .select(entries.custom_installation_movement, items.item_code,
                items.s_warehouse, items.t_warehouse, items.transfer_qty)
        .where((entries.custom_installation_work_order == work_order) & (entries.docstatus == 1))
    )
    if exclude:
        query = query.where(entries.name != exclude)
    if for_update:
        query = query.for_update()
    for movement, item, source, target, qty in query.run():
        if movement in MOVEMENTS:
            _, warehouse_field, sign = MOVEMENTS[movement]
            warehouse = target if warehouse_field == "t_warehouse" else source
            balance[item, warehouse] += sign * flt(qty)
    return balance


def get_team_custody_balance(exclude=None, for_update=False):
    """Team custody balance: (item, warehouse) -> qty across ALL work
    orders — READ-ONLY REPORTING helper only.

    It must NOT gate any posting: custody is per work order, so a
    consumption on one order may only use parts issued for that order
    (see get_balance() and validate_movement()). Only Custody Issue
    entries the technician has confirmed (custom_installation_received_by
    set) count as received; Consumption and Custody Return entries count
    for every work order. Used by the Desk warehouse page team view.
    """
    balance = defaultdict(float)
    entries = frappe.qb.DocType("Stock Entry")
    items = frappe.qb.DocType("Stock Entry Detail")
    query = (
        frappe.qb.from_(entries).inner_join(items).on(items.parent == entries.name)
        .select(entries.custom_installation_movement, entries.custom_installation_received_by,
                items.item_code, items.s_warehouse, items.t_warehouse, items.transfer_qty)
        .where(entries.docstatus == 1)
    )
    if exclude:
        query = query.where(entries.name != exclude)
    if for_update:
        query = query.for_update()
    for movement, received_by, item, source, target, qty in query.run():
        if movement not in MOVEMENTS:
            continue
        if movement == "Custody Issue" and not received_by:
            # Dispatched but not yet confirmed by the technician: not
            # in the team's hands yet, so not available to consume.
            continue
        _, warehouse_field, sign = MOVEMENTS[movement]
        warehouse = target if warehouse_field == "t_warehouse" else source
        balance[item, warehouse] += sign * flt(qty)
    return balance


def validate_movement(doc, method=None):
    order = doc.get("custom_installation_work_order")
    movement = doc.get("custom_installation_movement")
    if not (order or movement):
        return
    if not order or movement not in MOVEMENTS:
        frappe.throw(_("Set both the installation work order and stock movement."))
    purpose, warehouse_field, sign = MOVEMENTS[movement]
    if doc.purpose != purpose:
        frappe.throw(_("This installation movement requires stock purpose {0}.").format(purpose))
    status = frappe.db.get_value("Installation Work Order", order, "status", for_update=True)
    if status in ("Closed", "Cancelled"):
        frappe.throw(_("The installation work order must be open for stock changes."))
    if method != "before_cancel":
        if movement in ("Consumption", "Custody Return"):
            # The technician must have confirmed receiving this order's
            # own dispatch before any of its parts can be consumed or
            # returned.
            from installations.installations.api.parts_handover import require_receipt

            require_receipt(order)
        validate_usage_references(doc, order, movement)
    # Custody is per work order: consumption, issue and return all draw
    # on this order's own balance only. Parts issued for another order
    # are never available here, even when they sit in the same custody
    # warehouse.
    balance = get_balance(order, exclude=doc.name, for_update=True)
    if method != "before_cancel":
        for item in doc.items:
            balance[item.item_code, item.get(warehouse_field)] += sign * flt(item.transfer_qty)
    for (item, warehouse), qty in balance.items():
        if flt(qty, 6) < 0:
            frappe.throw(_("Insufficient custody for item {0} in {1}.").format(item, warehouse))


def validate_closure(work_order):
    """Closing requires a zero custody balance for this work order.

    Custody is per work order: any leftover parts must be consumed or
    returned to the source warehouse before the order closes — nothing
    stays in custody for another work order. The other close gates
    (work approval, posted used parts, submitted invoice or manager
    override, no unsettled money) live in InstallationWorkOrder.
    """
    if not frappe.db.has_column("Stock Entry", "custom_installation_work_order"):
        return
    frappe.db.get_value("Installation Work Order", work_order, "name", for_update=True)
    for (item, warehouse), qty in get_balance(work_order, for_update=True).items():
        if flt(qty, 6):
            frappe.throw(_("Settle custody for item {0} in {1} before closing.").format(item, warehouse))


def validate_usage_references(doc, order, movement):
    refs = [row.get("custom_installation_usage_row") for row in doc.items]
    refs = [ref for ref in refs if ref]
    if not refs:
        return
    if movement != "Consumption" or len(refs) != len(set(refs)):
        frappe.throw(_("A usage line can only be posted once as consumption."))
    from installations.installations.api.warehouse import posted_rows

    if set(refs) & posted_rows(order):
        frappe.throw(_("These parts were already posted as consumed."))
    work = frappe.get_doc("Installation Work Order", order)
    usage = {row.name: row for row in work.used_parts}
    for row in doc.items:
        ref = row.get("custom_installation_usage_row")
        if not ref:
            continue
        expected = usage.get(ref)
        if not expected or expected.item_code != row.item_code or flt(expected.qty - row.transfer_qty, 6):
            frappe.throw(_("The stock entry must match the recorded part and usage quantity."))
