import frappe
from frappe import _
from frappe.utils import flt, today


def price_context(work):
    """Resolve the selling price list and currency for service rows.

    Resolution order (Osama, 2026-12-15): the linked Sales Order's
    selling price list, then Selling Settings, then Standard Selling.
    The currency is the company currency, so a price stored in another
    currency is never silently used as if it were company money.
    """
    sales_order = work.get("sales_order")
    order = (
        frappe.db.get_value(
            "Sales Order",
            sales_order,
            ["selling_price_list", "currency", "company", "customer"],
            as_dict=True,
        )
        if sales_order
        else None
    )
    candidates = [
        order.selling_price_list if order else None,
        frappe.db.get_single_value("Selling Settings", "selling_price_list"),
        "Standard Selling",
    ]
    price_list = next(
        (
            candidate
            for candidate in candidates
            if candidate
            and frappe.db.exists(
                "Price List", {"name": candidate, "enabled": 1, "selling": 1}
            )
        ),
        None,
    )
    company = work.get("company") or (order.company if order else None)
    currency = (
        frappe.db.get_value("Company", company, "default_currency")
        if company
        else None
    ) or (order.currency if order else None)
    if not currency and price_list:
        currency = frappe.db.get_value("Price List", price_list, "currency")
    return price_list, currency or frappe.db.get_default("currency")


def service_price(item, customer, price_list, currency=None):
    """Current Item Price for a service, or None when the list has none.

    Customer-specific prices win over general ones, an exact stock-UOM
    price wins over a blank-UOM one, and only prices valid today in the
    company currency count.
    """
    if not (item and price_list):
        return None
    details = frappe.db.get_value(
        "Item", item, ["stock_uom", "is_stock_item", "disabled"], as_dict=True
    )
    if not details or details.is_stock_item or details.disabled:
        return None
    list_currency = frappe.db.get_value("Price List", price_list, "currency")
    if currency and list_currency and list_currency != currency:
        return None
    rows = frappe.db.sql(
        """
        SELECT price_list_rate
        FROM `tabItem Price`
        WHERE item_code = %(item)s
          AND price_list = %(price_list)s
          AND selling = 1
          AND IFNULL(currency, '') IN ('', %(currency)s)
          AND IFNULL(uom, '') IN ('', %(uom)s)
          AND IFNULL(customer, '') IN ('', %(customer)s)
          AND IFNULL(supplier, '') = ''
          AND IFNULL(valid_from, '2000-01-01') <= %(today)s
          AND IFNULL(valid_upto, '2500-12-31') >= %(today)s
        ORDER BY
          IF(IFNULL(customer, '') = '', 0, 1) DESC,
          IF(IFNULL(uom, '') = '', 0, 1) DESC,
          valid_from DESC,
          creation DESC
        LIMIT 1
        """,
        {
            "item": item,
            "price_list": price_list,
            "currency": currency or "",
            "uom": details.stock_uom or "",
            "customer": customer or "",
            "today": today(),
        },
    )
    return rows[0][0] if rows else None


@frappe.whitelist()
def get_service_price(
    item,
    work_order=None,
    sales_order=None,
    customer=None,
    company=None,
):
    """Price for the form, including a work order that is not saved yet."""
    if work_order and frappe.db.exists("Installation Work Order", work_order):
        work = frappe.get_doc("Installation Work Order", work_order)
        work.check_permission("write")
        sales_order = sales_order or work.sales_order
        customer = customer or work.customer
        company = company or work.company
    elif not (
        frappe.has_permission("Installation Work Order", "create")
        or frappe.has_permission("Installation Work Order", "write")
    ):
        frappe.throw(_("Not permitted"), frappe.PermissionError)
    if sales_order and not (customer and company):
        order = frappe.db.get_value(
            "Sales Order", sales_order, ["customer", "company"], as_dict=True
        )
        if order:
            customer = customer or order.customer
            company = company or order.company
    context = frappe._dict(
        sales_order=sales_order, customer=customer, company=company
    )
    price_list, currency = price_context(context)
    return {
        "rate": service_price(item, customer, price_list, currency),
        "currency": currency,
        "price_list": price_list,
    }


def update_service_prices(work):
    price_list, currency = price_context(work)
    previous = work.get_doc_before_save()
    old_rows = {row.name: row for row in previous.additional_services} if previous else {}
    for row in work.get("additional_services") or []:
        old = old_rows.get(row.name)
        row.currency = currency
        item_changed = bool(old and old.service_item != row.service_item)
        rate_carried_over = bool(
            old and flt(row.unit_rate) == flt(old.unit_rate)
        )
        # A typed non-zero rate is a manual override and is kept. The
        # price list fills an empty/zero rate, and re-fills when the
        # service changed while the old service's rate was carried over.
        # No price in the list leaves 0; it never blocks the save.
        if row.get("source") != "Sales Order" and (
            not flt(row.unit_rate)
            or (item_changed and rate_carried_over and not row.manual_price)
        ):
            rate = service_price(
                row.service_item, work.get("customer"), price_list, currency
            )
            row.unit_rate = rate if rate is not None else 0
            if rate is not None:
                row.manual_price = 0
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
    components); else the service-item qty; else 1 for an
    external installation."""
    count = work.get("installation_count_override")
    if count:
        return count
    lines = work.get("sales_items", [])
    # A bundle is any sales item that has components on this Work Order,
    # so a new bundle is counted without updating a name list.
    bundle_items = {row.bundle_item for row in (work.get("bundle_components") or [])}
    bundle_count = sum(flt(row.qty) for row in lines if row.item_code in bundle_items)
    service_item = work.get("service_item")
    count = bundle_count or sum(
        flt(row.qty) for row in lines if service_item and row.item_code == service_item
    )
    if not count and work.installation_job_type == "External Installation":
        count = 1
    return count or 0


def visit_summary(work):
    installation_count = installation_count_for(work)
    rows = work.get("collections") or []
    received = sum(flt(row.amount) for row in rows)
    pe_names = [row.payment_entry for row in rows if row.payment_entry]
    submitted_pes = (
        set(
            frappe.get_all(
                "Payment Entry",
                filters={"name": ["in", pe_names], "docstatus": 1},
                pluck="name",
            )
        )
        if pe_names
        else set()
    )
    # Cash is in the collector Employee's custody until deposited; a
    # non-cash row is settled for this banner when Accounts submits its
    # draft Payment Entry. Unsettled collections reduce the amount still
    # to collect without double-counting submitted Payment Entries.
    not_deposited = sum(
        flt(row.amount) for row in rows if row.payment_entry not in submitted_pes
    )
    unsettled = not_deposited
    names = set(
        frappe.get_all(
            "Sales Invoice",
            filters={
                "custom_installation_work_order": work.name,
                "docstatus": 1,
                "is_return": 0,
            },
            pluck="name",
        )
    )
    if work.sales_invoice:
        names.add(work.sales_invoice)
    if work.sales_order:
        names.update(
            frappe.get_all(
                "Sales Invoice Item",
                filters={"sales_order": work.sales_order, "docstatus": 1},
                pluck="parent",
            )
        )
    _, currency = price_context(work)
    invoices = (
        frappe.get_all(
            "Sales Invoice",
            filters={
                "name": ["in", list(names)],
                "docstatus": 1,
                "is_return": 0,
                "customer": work.customer,
                "currency": currency,
            },
            fields=["outstanding_amount"],
        )
        if names
        else []
    )
    manual_extra = uninvoiced_manual_services_total(work)
    # Owner rule (2026-12-14): the headline "Amount to collect" at the
    # top of the Work Order is the ORIGINAL amount and must not decrease
    # as collections are recorded. ``due`` below stays the remaining
    # balance (reports aggregate it); ``original`` adds back exactly the
    # collections that reduced ``due``, so recording a collection moves
    # money from remaining to received without changing the headline.
    if invoices:
        due = sum(flt(row.outstanding_amount) for row in invoices) - unsettled + manual_extra
        original = due + received
        basis = "Submitted invoices"
    elif work.get("collection_target_set"):
        due = flt(work.collection_target) - received + manual_extra
        original = flt(work.collection_target) + manual_extra
        basis = "Collection target"
    elif manual_extra:
        due, basis = manual_extra, "Additional services"
        original = manual_extra
    else:
        due, basis, original = None, None, None
    customer_name = (
        frappe.db.get_value("Customer", work.customer, "customer_name")
        if work.customer
        else None
    )
    return {
        "customer_name": customer_name or work.customer,
        "installation_count": installation_count or 0,
        "amount_received": received,
        "amount_not_deposited": not_deposited,
        "amount_to_collect": max(flt(due), 0) if due is not None else None,
        "amount_remaining": max(flt(due), 0) if due is not None else None,
        "amount_to_collect_original": (
            max(flt(original), 0) if original is not None else None
        ),
        "collection_basis": basis,
        "currency": currency,
    }


def collection_options(work):
    """Banner collection options for the assigned collector Employee."""
    from installations.installations.api.schedule_access import employees_for_user
    from installations.installations.doctype.installation_work_order.installation_work_order import (
        team_assignments,
    )

    my_employees = set(employees_for_user(frappe.session.user))
    assignments = [
        row for row in team_assignments(work) if row.role in ("Technician", "Driver")
    ]
    on_team = any(row.employee in my_employees for row in assignments)
    collectors = []
    if on_team:
        collectors = [
            {"value": row.employee, "label": row.employee_name or row.employee}
            for row in assignments
        ]
    current_collector = next(
        (row.employee for row in assignments if row.employee in my_employees), None
    )
    modes = frappe.get_all(
        "Mode of Payment",
        filters={"enabled": 1},
        fields=["name", "type"],
        order_by="name asc",
    )
    cash = next((row.name for row in modes if row.type == "Cash"), None)
    return {
        "collectors": collectors,
        "modes": [row.name for row in modes],
        "default_mode": cash,
        "can_record": bool(on_team and work.status == "In Progress"),
        "is_assigned_collector": bool(on_team),
        "collection_blocked_by_status": bool(
            on_team and work.status != "In Progress"
        ),
        "current_collector": current_collector,
    }


def collection_rows(work):
    """The saved Collections rows exactly as the grid should show them.

    Same-type collections aggregate on one row server-side, so the
    client replaces its grid with this list instead of appending the
    returned row — appending showed the aggregated total as a new row
    while the old row stayed visible until a manual refresh.
    """
    return [
        {
            "name": row.name,
            "idx": row.idx,
            "collector": row.collector,
            "collector_name": row.collector_name,
            "amount": row.amount,
            "mode_of_payment": row.mode_of_payment,
            "payment_entry": row.payment_entry,
            "journal_entry": row.journal_entry,
        }
        for row in work.get("collections") or []
    ]


@frappe.whitelist()
def get_visit_panel(work_order):
    work = frappe.get_doc("Installation Work Order", work_order)
    work.check_permission("read")
    return {
        "summary": visit_summary(work),
        "collection_options": collection_options(work),
        "collections": collection_rows(work),
        "modified": str(work.modified),
    }


@frappe.whitelist(methods=["POST"])
def record_collection(work_order, collector, amount, mode_of_payment, reference=None):
    work = frappe.get_doc("Installation Work Order", work_order)
    work.check_permission("read")
    if work.status != "In Progress":
        frappe.throw(
            _(
                "Collections can only be recorded or changed while the "
                "work order is In Progress. Start the work first, and "
                "record collections before Finish Work."
            )
        )
    options = collection_options(work)
    if collector not in {row["value"] for row in options["collectors"]}:
        frappe.throw(_("You are not permitted to record collection for this employee."), frappe.PermissionError)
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
    # Collections of the same type aggregate on ONE row (Osama,
    # 2026-12-14): another collection by the same collector through
    # the same mode of payment adds to the existing row instead of a
    # new row, so Finish Work makes one voucher for the total (one
    # custody Journal Entry for cash). A different mode or a
    # different collector is a separate row. A row whose voucher is
    # already submitted (work returned after Finish) is locked and
    # never aggregated into — that money starts a fresh row.
    existing = None
    for row in work.get("collections") or []:
        if row.collector != collector or row.mode_of_payment != mode_of_payment:
            continue
        if row.journal_entry and frappe.db.get_value(
            "Journal Entry", row.journal_entry, "docstatus"
        ) == 1:
            continue
        if row.payment_entry and frappe.db.get_value(
            "Payment Entry", row.payment_entry, "docstatus"
        ) == 1:
            continue
        existing = row
        break
    if existing is not None:
        existing.amount = flt(existing.amount) + flt(amount)
        new_row = existing
        # The row amount grew by this event; the activity log records
        # the event itself (this amount), not a row-amount update.
        work._collection_event = {
            "collector": collector,
            "amount": flt(amount),
            "mode_of_payment": mode_of_payment,
            "row_name": existing.name,
        }
    else:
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
            "modified": str(work.modified),
            "collections": collection_rows(work),
            "collection_row": {
                "name": new_row.name, "collector": new_row.collector,
                "collector_name": new_row.collector_name,
                "amount": new_row.amount, "mode_of_payment": new_row.mode_of_payment,
                "payment_entry": new_row.payment_entry, "journal_entry": new_row.journal_entry,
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
