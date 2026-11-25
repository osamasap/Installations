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
    """Shared team custody balance: (item, warehouse) -> qty across ALL
    work orders.

    Custody is shared by the whole installation team, not per work order:
    parts requested for one order, received by the technician into the
    custody warehouse, stay available for any work order. Only Custody
    Issue entries the technician has confirmed (custom_installation_received_by
    set) count as received; Consumption and Custody Return entries count
    for every work order. The custody warehouse Bin stock is the same
    truth — this is the movement-based view of it.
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
        if movement == "Custody Return":
            # Returning the remainder of this order's own dispatch: the
            # technician must have confirmed receiving that dispatch.
            from installations.installations.api.parts_handover import require_receipt

            require_receipt(order)
        validate_usage_references(doc, order, movement)
    if movement == "Consumption":
        # Shared team custody: consumption draws on parts received by
        # the team for ANY work order, not only this order's dispatch.
        # The team balance only counts Custody Issues the technician
        # has confirmed, so it is itself the receipt check.
        balance = get_team_custody_balance(exclude=doc.name, for_update=True)
        if method != "before_cancel":
            for item in doc.items:
                key = (item.item_code, item.get(warehouse_field))
                if flt(balance.get(key, 0), 6) <= 0:
                    frappe.throw(
                        _("Item {0} is not in team custody. The technician must confirm receiving the spare parts first.").format(item.item_code)
                    )
                balance[key] += sign * flt(item.transfer_qty)
            # Only this document's items are checked: a legacy negative
            # team balance on an unrelated item must not block a valid
            # consumption of another item.
            for item in doc.items:
                qty = flt(balance[item.item_code, item.get(warehouse_field)], 6)
                if qty < 0:
                    frappe.throw(
                        _("Insufficient custody for item {0} in {1}.").format(
                            item.item_code, item.get(warehouse_field)
                        )
                    )
    else:
        # Custody Issue / Custody Return stay per work order: the
        # dispatched quantities must match the approved request for
        # this order exactly (validate_dispatch enforces it).
        balance = get_balance(order, exclude=doc.name, for_update=True)
        if method != "before_cancel":
            for item in doc.items:
                balance[item.item_code, item.get(warehouse_field)] += sign * flt(item.transfer_qty)
        for (item, warehouse), qty in balance.items():
            if flt(qty, 6) < 0:
                frappe.throw(_("Insufficient custody for item {0} in {1}.").format(item, warehouse))


def validate_closure(work_order):
    """Closing no longer requires a zero custody balance.

    Custody is shared by the whole team: leftover parts stay in the
    custody warehouse after one order closes, so the next order can use
    them. Closing still requires work approval, posted used parts, a
    submitted invoice (or the manager override) and no draft field
    receipts — those gates live in InstallationWorkOrder.validate().
    """
    return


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
