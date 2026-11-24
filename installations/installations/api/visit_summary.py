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


def visit_summary(work):
    from installations.installations.api.sales_order import INSTALLATION_BUNDLES, INSTALLATION_SERVICE_ITEM

    installation_count = work.get("installation_count_override")
    if not installation_count:
        lines = work.get("sales_items", [])
        bundle_count = sum(flt(row.qty) for row in lines if row.item_code in INSTALLATION_BUNDLES)
        installation_count = bundle_count or sum(flt(row.qty) for row in lines if row.item_code == INSTALLATION_SERVICE_ITEM)
        if not installation_count and work.installation_job_type == "External Installation":
            installation_count = 1

    amounts = frappe.get_all("Installation Field Receipt",
        filters={"work_order": work.name, "docstatus": ["<", 2]},
        fields=["amount", "docstatus"])
    received = sum(flt(row.amount) for row in amounts)
    unsettled = sum(flt(row.amount) for row in amounts if row.docstatus == 0)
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
    elif work.sales_order:
        order = frappe.db.get_value("Sales Order", work.sales_order,
            ["grand_total", "rounded_total", "advance_paid"], as_dict=True)
        due = flt(order.rounded_total or order.grand_total) - max(flt(order.advance_paid), received)
        basis = "Sales order estimate"
    else:
        due, basis = None, None
    customer_name = frappe.db.get_value("Customer", work.customer, "customer_name") if work.customer else None
    return {"customer_name": customer_name or work.customer,
            "installation_count": installation_count or 0, "amount_received": received,
            "amount_to_collect": max(flt(due), 0) if due is not None else None,
            "collection_basis": basis, "currency": currency}


def collection_options(work):
    if not frappe.has_permission("Installation Field Receipt", "create"):
        return {"collectors": [], "modes": [], "default_mode": None, "can_record": False}
    roles = set(frappe.get_roles())
    staff = bool(roles & {"Accounts User", "Accounts Manager", "System Manager", "Installation Manager"})
    collectors = []
    for row in work.team:
        if row.role not in ("Technician", "Driver"):
            continue
        from installations.installations.api.schedule_access import get_member_login

        user = get_member_login(row.team_member)
        if staff or user == frappe.session.user:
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
    options = collection_options(work)
    if collector not in {row["value"] for row in options["collectors"]}:
        frappe.throw(_("You are not permitted to record collection for this team member."), frappe.PermissionError)
    if mode_of_payment not in options["modes"]:
        frappe.throw(_("Choose an enabled mode of payment."))
    if flt(amount) <= 0:
        frappe.throw(_("Enter a positive collected amount."))
    # Cap the collection at the amount due (when a due amount is known
    # from invoices, a collection target or the Sales Order). When no
    # basis exists (e.g. an external job with no invoice yet) there is
    # no cap — the Field Receipt validate() is the backstop.
    summary = visit_summary(work)
    due = summary.get("amount_to_collect")
    if due is not None and flt(amount) > flt(due):
        frappe.throw(
            _("Collected amount cannot exceed the amount due ({0}).").format(
                frappe.utils.fmt_money(flt(due), currency=summary.get("currency"))
            )
        )
    receipt = frappe.get_doc({
        "doctype": "Installation Field Receipt", "work_order": work.name,
        "collector": collector, "amount": amount, "mode_of_payment": mode_of_payment,
        "receipt_reference": reference,
    }).insert()
    return {"receipt": receipt.name, "summary": visit_summary(work)}


@frappe.whitelist(methods=["POST"])
def set_received_amount(work_order, amount):
    """Set the total received amount for a Work Order (while it is still open).

    The Field Receipts stay the single source of truth for received money:
    - Increasing the total creates a new Draft Field Receipt for the
      difference, through the existing record_collection flow (so the
      collection cap and the collector/mode rules still apply).
    - Decreasing the total shrinks or cancels DRAFT Field Receipts that
      have no settlement payment linked (newest first). Submitted or
      settled receipts are never touched; if the reduction cannot be
      absorbed by draft receipts, a clear error is raised.
    The amount is editable only while the Work Order is not Closed or
    Cancelled. The caller must already be allowed to record collection
    (collection_options.can_record); for a decrease, a non-staff caller
    may only touch receipts they collected themselves.
    """
    from installations.installations.api.schedule_access import get_member_login

    work = frappe.get_doc("Installation Work Order", work_order)
    work.check_permission("read")
    if work.status in ("Closed", "Cancelled"):
        frappe.throw(_("The work order is closed; the received amount cannot be changed."))
    new_total = flt(amount)
    if new_total < 0:
        frappe.throw(_("Enter a non-negative received amount."))
    summary = visit_summary(work)
    current = flt(summary.get("amount_received"))
    delta = flt(new_total - current, 2)
    if not delta:
        return {"summary": summary}
    options = collection_options(work)
    if delta > 0:
        if not options.get("can_record"):
            frappe.throw(_("You are not permitted to record collection for this work order."))
        collectors = options.get("collectors") or []
        if not collectors:
            frappe.throw(_("Assign a technician or driver to this work order to record collection."))
        modes = options.get("modes") or []
        if not modes:
            frappe.throw(_("Enable a payment method to record collection."))
        collector = collectors[0]["value"]
        mode = options.get("default_mode") or modes[0]
        # record_collection enforces the cap (delta must not exceed the
        # amount due) and creates a Draft Field Receipt for the difference.
        record_collection(work_order, collector, delta, mode)
    else:
        remaining = -delta
        receipts = frappe.get_all(
            "Installation Field Receipt",
            filters={"work_order": work.name, "docstatus": 0},
            fields=["name", "amount", "payment_entry", "collector", "creation"],
            order_by="creation desc",
        )
        eligible = [r for r in receipts if not r.payment_entry]
        eligible_total = sum(flt(r.amount) for r in eligible)
        min_total = flt(current - eligible_total, 2)
        if new_total < min_total:
            frappe.throw(
                _("The received amount cannot be reduced below {0} because {1} is already in submitted or settled receipts. Cancel a submitted receipt to reduce it further.").format(
                    frappe.utils.fmt_money(min_total, currency=summary.get("currency")),
                    frappe.utils.fmt_money(flt(current - min_total), currency=summary.get("currency")),
                )
            )
        # Plan the reduction first (newest draft receipts first), then
        # verify the caller may touch each receipt before changing any.
        roles = set(frappe.get_roles())
        staff = bool(roles & {"Accounts User", "Accounts Manager", "System Manager", "Installation Manager"})
        plan = []
        left = remaining
        for row in eligible:
            if left <= 0:
                break
            amt = flt(row.amount)
            if left >= amt:
                plan.append((row, "delete", None))
                left = flt(left - amt, 2)
            else:
                plan.append((row, "reduce", flt(amt - left, 2)))
                left = 0
        for row, _action, _new in plan:
            if not staff and get_member_login(row.collector) != frappe.session.user:
                frappe.throw(_("You can only change receipts you collected yourself."))
        for row, action, new_amt in plan:
            if action == "delete":
                frappe.delete_doc("Installation Field Receipt", row.name, ignore_permissions=True)
            else:
                doc = frappe.get_doc("Installation Field Receipt", row.name)
                doc.amount = new_amt
                doc.save(ignore_permissions=True)
    return {"summary": visit_summary(work)}
