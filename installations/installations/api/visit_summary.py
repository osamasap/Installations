import frappe
from frappe import _
from frappe.utils import flt, today


def price_context(work):
    if work.sales_order:
        return frappe.db.get_value("Sales Order", work.sales_order,
            ["selling_price_list", "currency"])
    price_list = frappe.db.get_single_value("Selling Settings", "selling_price_list")
    currency = frappe.db.get_value("Price List", price_list, "currency") if price_list else None
    return price_list, currency or frappe.db.get_default("currency")


def service_price(item, customer, price_list):
    from erpnext.stock.get_item_details import get_item_price

    details = frappe.db.get_value("Item", item, ["stock_uom", "is_stock_item"], as_dict=True)
    if not (details and price_list) or details.is_stock_item:
        return None
    ctx = {"price_list": price_list, "uom": details.stock_uom,
           "customer": customer, "transaction_date": today()}
    prices = get_item_price(ctx, item) or get_item_price(ctx, item, ignore_party=True)
    return prices[0].price_list_rate if prices else None


@frappe.whitelist()
def get_service_price(work_order, item):
    work = frappe.get_doc("Installation Work Order", work_order)
    work.check_permission("write")
    price_list, currency = price_context(work)
    return {"rate": service_price(item, work.customer, price_list), "currency": currency}


def update_service_prices(work):
    price_list, currency = price_context(work)
    previous = work.get_doc_before_save()
    old_rows = {row.name: row for row in previous.additional_services} if previous else {}
    for row in work.additional_services:
        old = old_rows.get(row.name)
        row.currency = currency
        if not row.manual_price and (not old or old.service_item != row.service_item or not old.currency):
            rate = service_price(row.service_item, work.customer, price_list)
            if rate is None and row.customer_approved:
                frappe.throw(_("Set a manual price for row {0}; no selling price was found.").format(row.idx))
            row.unit_rate = rate
            if rate is None:
                row.currency = None
        if flt(row.unit_rate) < 0:
            frappe.throw(_("Service unit price cannot be negative."))
        row.line_amount = flt(flt(row.unit_rate) * flt(row.qty), row.precision("line_amount"))


def installation_count_for(work):
    """Number of AC units to install on a Work Order (the same count the
    banner and the map show). Override wins; else the qty of sales items
    that are bundles (any item with components on this order, plus the
    known bundle names); else the service-item qty; else 1 for an
    external installation."""
    from installations.installations.api.sales_order import (
        INSTALLATION_BUNDLES,
        INSTALLATION_SERVICE_ITEM,
    )

    count = work.get("installation_count_override")
    if count:
        return count
    lines = work.get("sales_items", [])
    # A bundle is any sales item that has components on this Work
    # Order (dynamic — a new bundle is counted without updating a
    # name list), plus the known bundle names for work orders
    # created before the components were recorded. (WO-2026-00043:
    # 1 Haier + 1 Carrier showed 1 because Carrier was not in the
    # name list; the components list both bundles, so it is 2.)
    bundle_items = {row.bundle_item for row in (work.get("bundle_components") or [])}
    bundle_items |= set(INSTALLATION_BUNDLES)
    bundle_count = sum(flt(row.qty) for row in lines if row.item_code in bundle_items)
    count = bundle_count or sum(
        flt(row.qty) for row in lines if row.item_code == INSTALLATION_SERVICE_ITEM
    )
    if not count and work.installation_job_type == "External Installation":
        count = 1
    return count or 0


def visit_summary(work):
    installation_count = installation_count_for(work)

    receipts = frappe.get_all("Installation Field Receipt",
        filters={"work_order": work.name, "docstatus": ["<", 2]},
        fields=["amount", "docstatus", "payment_entry"])
    received = sum(flt(row.amount) for row in receipts)
    unsettled = sum(flt(row.amount) for row in receipts if row.docstatus == 0)
    # Collected but not yet deposited/settled: a receipt counts as settled
    # only when it is submitted AND its settlement Payment Entry is
    # submitted. Everything else (a draft receipt, or a receipt whose
    # payment is still a draft) is money the collector still holds.
    pe_names = [row.payment_entry for row in receipts if row.docstatus == 1 and row.payment_entry]
    submitted_pes = set(frappe.get_all("Payment Entry",
        filters={"name": ["in", pe_names], "docstatus": 1}, pluck="name")) if pe_names else set()
    not_deposited = sum(flt(row.amount) for row in receipts
        if not (row.docstatus == 1 and row.payment_entry in submitted_pes))
    names = set(frappe.get_all("Sales Invoice",
        filters={"custom_installation_work_order": work.name, "docstatus": 1, "is_return": 0},
        pluck="name"))
    if work.sales_invoice:
        names.add(work.sales_invoice)
    if work.sales_order:
        names.update(frappe.get_all("Sales Invoice Item",
            filters={"sales_order": work.sales_order, "docstatus": 1}, pluck="parent"))
    _, currency = price_context(work)
    invoices = frappe.get_all("Sales Invoice", filters={"name": ["in", list(names)],
        "docstatus": 1, "is_return": 0, "customer": work.customer, "currency": currency},
        fields=["outstanding_amount"]) if names else []
    if invoices:
        due = sum(flt(row.outstanding_amount) for row in invoices) - unsettled
        basis = "Submitted invoices"
    elif work.get("collection_target_set"):
        due = flt(work.collection_target) - received
        basis = "Collection target"
    else:
        # No submitted invoice and no collection target: do not fall back
        # to the Sales Order total. The order value is only an estimate
        # and the amount to collect is set by the invoice (or the target)
        # once it exists; until then the banner shows "Pending confirmation".
        due, basis = None, None
    customer_name = frappe.db.get_value("Customer", work.customer, "customer_name") if work.customer else None
    return {"customer_name": customer_name or work.customer,
            "installation_count": installation_count or 0, "amount_received": received,
            "amount_not_deposited": not_deposited,
            "amount_to_collect": max(flt(due), 0) if due is not None else None,
            "collection_basis": basis, "currency": currency}


def collection_options(work):
    if not frappe.has_permission("Installation Field Receipt", "create"):
        return {"collectors": [], "modes": [], "default_mode": None, "can_record": False}
    roles = set(frappe.get_roles())
    staff = bool(roles & {"Accounts User", "Accounts Manager", "System Manager", "Installation Manager"})
    from installations.installations.doctype.installation_work_order.installation_work_order import (
        team_assignments,
    )

    # Who may record a collection for this work order: staff (anyone),
    # or a team member on this order — who may pick ANY Technician/Driver
    # on the order, because the driver has no login and the technician
    # records the collection on the driver's behalf when the driver is
    # the one who took the cash from the customer.
    assignments = [row for row in team_assignments(work) if row.role in ("Technician", "Driver")]
    on_team = False
    for row in assignments:
        from installations.installations.api.schedule_access import get_member_login

        if get_member_login(row.team_member) == frappe.session.user:
            on_team = True
            break
    collectors = []
    if staff or on_team:
        for row in assignments:
            collectors.append({"value": row.team_member, "label": row.member_name or row.team_member})
    modes = frappe.get_all("Mode of Payment", filters={"enabled": 1},
                          fields=["name", "type"], order_by="name asc")
    cash = next((row.name for row in modes if row.type == "Cash"), None)
    return {"collectors": collectors, "modes": [row.name for row in modes],
            "default_mode": cash, "can_record": True}


@frappe.whitelist()
def get_visit_panel(work_order):
    work = frappe.get_doc("Installation Work Order", work_order)
    work.check_permission("read")
    return {"summary": visit_summary(work), "collection_options": collection_options(work)}


@frappe.whitelist(methods=["POST"])
def record_collection(work_order, collector, amount, mode_of_payment, reference=None):
    work = frappe.get_doc("Installation Work Order", work_order)
    work.check_permission("read")
    if work.status in ("Closed", "Cancelled"):
        frappe.throw(_("This work order is closed; no more amounts can be received."))
    options = collection_options(work)
    if collector not in {row["value"] for row in options["collectors"]}:
        frappe.throw(_("You are not permitted to record collection for this team member."), frappe.PermissionError)
    if mode_of_payment not in options["modes"]:
        frappe.throw(_("Choose an enabled mode of payment."))
    if flt(amount) <= 0:
        frappe.throw(_("Enter a positive collected amount."))
    # Over-collection: the new receipt must not push the total collected
    # past the amount to collect (invoice outstanding / collection target
    # / sales order estimate, whichever the summary uses). When the amount
    # to collect is unknown (None) or zero, there is no target to check
    # against, so the receipt is allowed as-is — never clamped silently.
    summary = visit_summary(work)
    due = summary["amount_to_collect"]
    if due:
        if flt(amount) + flt(summary["amount_received"]) > flt(due):
            frappe.throw(
                _("Collected amount cannot exceed the amount due ({0}).").format(due)
            )
    receipt = frappe.get_doc({
        "doctype": "Installation Field Receipt", "work_order": work.name,
        "collector": collector, "amount": amount, "mode_of_payment": mode_of_payment,
        "receipt_reference": reference,
    }).insert()
    return {"receipt": receipt.name, "summary": visit_summary(work)}


@frappe.whitelist(methods=["POST"])
def set_received_amount(work_order, amount):
    """Disabled: the received amount is no longer editable from the banner.

    The banner shows the amount read-only at all times (even while the
    order is open). Collections must be recorded through the Field
    Receipt entry (record_collection), where the collector is specified
    and recorded — typing a total in the banner did not record who
    collected the money, so the banner input was removed. This endpoint
    is kept only so a stale caller gets a clear message instead of a
    cryptic "method not found" error.
    """
    frappe.throw(
        _("Record the collection from the Field Receipt entry, where the collector is recorded.")
    )
