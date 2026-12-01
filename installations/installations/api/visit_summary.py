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


def set_services_totals(work):
    """Total of the Services table and the manual (not from the Sales
    Order) part, shown under the table on the Supervisor tab (Osama,
    2026-12-01). The Services table holds both the order's services
    (read-only rows, source "Sales Order") and the manually added
    services; only the manual part is extra money on top of the order."""
    rows = work.get("additional_services") or []
    work.services_total = sum(flt(row.line_amount) for row in rows)
    work.manual_services_total = sum(
        flt(row.line_amount) for row in rows if row.get("source") != "Sales Order"
    )


def uninvoiced_manual_services_total(work):
    """Manual services not yet on a submitted invoice.

    These are extra money the customer owes on top of the order, so they
    increase the amount to collect. A row already invoiced (a submitted
    Sales Invoice Item points at it) is excluded, so it is never counted
    twice — the invoice outstanding already carries it. The supervisor
    adding a manual service with a price is the approval (Osama,
    2026-12-01) — the Customer Approved checkbox is kept as a record,
    it does not gate the amount, because a priced service the supervisor
    entered is money the customer owes."""
    total = 0
    for row in work.get("additional_services") or []:
        if row.get("source") == "Sales Order":
            continue
        if frappe.db.exists(
            "Sales Invoice Item",
            {"custom_installation_service_row": row.name, "docstatus": 1},
        ):
            continue
        total += flt(row.line_amount)
    return total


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

    # The received amount is the total of the Collections tab rows
    # (Osama, 2026-12-01): every collection from the customer is a
    # row there, whatever the payment mode. Field Receipts are only a
    # legacy mirror — a row recorded through record_collection has no
    # receipt at all, so summing receipts showed 0 on orders like
    # WO-2026-00053 even though the money was collected.
    rows = work.get("collections") or []
    received = sum(flt(row.amount) for row in rows)
    receipt_names = [row.field_receipt for row in rows if row.field_receipt]
    # Legacy orphan receipts: a Field Receipt with no mirroring
    # Collections row (its row was deleted, or the receipt was made
    # standalone in the old flow). It is still money collected from
    # the customer, so it counts once here — never double-counted,
    # because mirrored receipts are already in the rows above
    # (WO-2026-00014: IFR-2026-00001, 250, has no row).
    orphans = frappe.get_all("Installation Field Receipt",
        filters={"work_order": work.name, "docstatus": ["<", 2],
                 "name": ["not in", receipt_names]} if receipt_names else
                {"work_order": work.name, "docstatus": ["<", 2]},
        fields=["amount", "docstatus", "payment_entry"])
    received += sum(flt(row.amount) for row in orphans)
    # Collected but not yet deposited/settled: a row counts as settled
    # only when its receipt Payment Entry is submitted. Cash sits in
    # the collector's custody (submitted custody Journal Entry) until
    # it is deposited, so a cash row counts as not deposited; a
    # non-cash row counts once Accounts submits its draft receipt.
    # A row mirrored from a legacy Field Receipt settles through the
    # receipt instead (submitted receipt with a submitted Payment
    # Entry). Unsettled is the same total: money already collected
    # but not yet applied to the invoice, so the amount still to
    # collect is reduced by it (a submitted receipt Payment Entry
    # already reduces the invoice outstanding, so it is not
    # subtracted twice).
    pe_names = [row.payment_entry for row in rows if row.payment_entry]
    pe_names += [row.payment_entry for row in orphans if row.payment_entry]
    submitted_pes = set(frappe.get_all("Payment Entry",
        filters={"name": ["in", pe_names], "docstatus": 1}, pluck="name")) if pe_names else set()
    settled_receipts = set(frappe.get_all("Installation Field Receipt",
        filters={"name": ["in", receipt_names], "docstatus": 1,
                 "payment_entry": ["in", list(submitted_pes)]},
        pluck="name")) if receipt_names and submitted_pes else set()
    def _is_settled(row):
        if row.field_receipt:
            return row.field_receipt in settled_receipts
        return row.payment_entry in submitted_pes
    not_deposited = sum(flt(row.amount) for row in rows if not _is_settled(row))
    not_deposited += sum(flt(row.amount) for row in orphans
        if not (row.docstatus == 1 and row.payment_entry in submitted_pes))
    unsettled = not_deposited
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
    # Manually added services (Osama, 2026-12-01) increase the amount
    # to collect: they are extra money on top of the order, so they are
    # added to the amount due until they are invoiced (then the invoice
    # outstanding carries them and they drop out of this addition).
    manual_extra = uninvoiced_manual_services_total(work)
    if invoices:
        due = sum(flt(row.outstanding_amount) for row in invoices) - unsettled + manual_extra
        basis = "Submitted invoices"
    elif work.get("collection_target_set"):
        due = flt(work.collection_target) - received + manual_extra
        basis = "Collection target"
    elif manual_extra:
        due, basis = manual_extra, "Additional services"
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
        return {"collectors": [], "modes": [], "default_mode": None, "can_record": False,
                "current_collector": None}
    from installations.installations.doctype.installation_work_order.installation_work_order import (
        team_assignments,
    )
    from installations.installations.api.schedule_access import team_members_for_user

    # Only a Technician/Driver assigned to THIS work order may record
    # a collection, and only for a Technician/Driver on the same order
    # (the driver has no login, so the technician records the
    # collection on the driver's behalf when the driver took the cash).
    # Supervisors/managers and accounts staff do not record
    # collections — Accounts reviews and submits the draft Payment
    # Entry the collection creates. The banner
    # collection form is a field-team tool, so it is hidden from
    # everyone who is not on this order's team.
    my_members = set(team_members_for_user(frappe.session.user))
    assignments = [row for row in team_assignments(work) if row.role in ("Technician", "Driver")]
    on_team = any(row.team_member in my_members for row in assignments)
    collectors = []
    if on_team:
        for row in assignments:
            collectors.append({"value": row.team_member, "label": row.member_name or row.team_member})
    # The collector is the person who is logged in and recording — the
    # banner shows their own name and does not let them change it, so a
    # collection is always recorded in the name of the person who
    # actually took the cash (and it settles into their own custody
    # account). A driver without a login is recorded from the
    # Collections tab, where the technician picks the driver.
    current_collector = next(
        (row.team_member for row in assignments if row.team_member in my_members), None
    )
    modes = frappe.get_all("Mode of Payment", filters={"enabled": 1},
                          fields=["name", "type"], order_by="name asc")
    cash = next((row.name for row in modes if row.type == "Cash"), None)
    return {"collectors": collectors, "modes": [row.name for row in modes],
            "default_mode": cash, "can_record": bool(on_team),
            "current_collector": current_collector}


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
    # The banner collector is the person who is logged in and recording
    # — it is shown locked in the form, and the server enforces it too,
    # so a collection is always recorded in the name of the person who
    # actually took the cash. A driver without a login is recorded from
    # the Collections tab, where the technician picks the driver.
    if options.get("current_collector") and collector != options["current_collector"]:
        frappe.throw(_("The collector must be the user who is logged in."), frappe.PermissionError)
    if mode_of_payment not in options["modes"]:
        frappe.throw(_("Choose an enabled mode of payment."))
    if flt(amount) <= 0:
        frappe.throw(_("Enter a positive collected amount."))
    # No over-collection block: the amount a technician/driver collects
    # from the customer is not capped at the invoice amount — the
    # collected cash is what it is, and the settlement allocates it
    # against invoices / the sales order (capped there) with any excess
    # left unallocated for the cashier to review.
    # The collection records the row ONLY — no voucher is created here
    # (Osama, 2026-11-30). The voucher is made once, at Finish Work:
    # a custody Journal Entry for cash, a standard receipt Payment
    # Entry for Insta / Wallet. The Collections tab row is the record
    # of the collection and carries the voucher link once it exists.
    work.append("collections", {
        "collector": collector, "amount": amount,
        "mode_of_payment": mode_of_payment,
    })
    new_row = work.get("collections")[-1]
    work.save(ignore_permissions=True)
    # Payment received (Osama, 2026-12-01): notify the order's crew —
    # the notification panel above the cash card shows it. The person
    # who recorded it is not notified of their own action.
    from installations.installations.api.technician_notifications import (
        _fmt_amount,
        notify_team,
    )

    notify_team(
        work,
        _("Payment of {0} received on work order {1}").format(
            _fmt_amount(amount), work.name
        ),
        exclude_user=frappe.session.user,
    )
    return {"payment_entry": None, "journal_entry": None, "summary": visit_summary(work),
            "collection_row": {
                "name": new_row.name, "collector": new_row.collector,
                "amount": new_row.amount, "mode_of_payment": new_row.mode_of_payment,
                "payment_entry": new_row.payment_entry, "journal_entry": new_row.journal_entry,
                "field_receipt": new_row.field_receipt,
            }}


@frappe.whitelist(methods=["POST"])
def set_received_amount(work_order, amount):
    """Disabled: the received amount is no longer editable from the banner.

    The banner shows the amount read-only at all times (even while the
    order is open). Collections must be recorded through the collection
    entry (record_collection), where the collector is specified
    and recorded — typing a total in the banner did not record who
    collected the money, so the banner input was removed. This endpoint
    is kept only so a stale caller gets a clear message instead of a
    cryptic "method not found" error.
    """
    frappe.throw(
        _("Record the collection from the collection entry, where the collector is recorded.")
    )
