import frappe
from frappe import _
from frappe.utils import flt

from installations.installations.api.visit_summary import price_context, service_price


def has_billable_service_items(work):
    """Whether a WO invoice draft would contain any service item.

    Owner rule (2026-12-15): the invoice buttons only appear when
    service items were added that will be calculated in the draft.
    That is exactly what make_invoice bills: manually added
    additional-service rows (source is not "Sales Order" - those are
    already on the Sales Order's own invoice) not yet on a submitted
    invoice, plus the main service item of an external work order.
    A zero-priced row still counts: it is calculated in the draft.
    """
    for row in work.get("additional_services", []):
        if row.get("source") == "Sales Order":
            continue
        if not row.get("service_item") or not (row.get("qty") or 0) > 0:
            continue
        if row.get("name") and frappe.db.exists("Sales Invoice Item", {
            "custom_installation_service_row": row.name, "docstatus": 1,
        }):
            continue
        return True
    if (not work.get("sales_order")
            and work.get("installation_job_type") in (
                "External Installation", "External Maintenance")
            and work.get("service_item")):
        return True
    return False


@frappe.whitelist()
def make_invoice(source_name):
    work = frappe.get_doc("Installation Work Order", source_name)
    work.check_permission("read")
    frappe.has_permission("Sales Invoice", "create", throw=True)
    if work.status == "Cancelled":
        frappe.throw(_("A cancelled work order cannot be billed."))
    if not work.get("work_approved"):
        frappe.throw(_("Approve the work before billing."))
    if not has_billable_service_items(work):
        frappe.throw(_(
            "There are no added service items to invoice on this work order."
        ))
    # One invoice per work order (owner, 2026-12-15): an existing
    # draft blocks a second draft until it is deleted; a submitted
    # invoice blocks billing again entirely.
    existing = frappe.get_list("Sales Invoice", filters={
        "custom_installation_work_order": work.name,
        "docstatus": ["in", [0, 1]],
    }, fields=["name", "docstatus"], limit_page_length=1)
    if existing:
        if existing[0].docstatus == 1:
            frappe.throw(_(
                "This work order already has submitted invoice {0}. "
                "Another invoice draft cannot be created."
            ).format(existing[0].name))
        frappe.throw(_(
            "Invoice draft {0} already exists for this work order. "
            "Delete it first if you want to create another draft."
        ).format(existing[0].name))

    if work.sales_order:
        # A WO from a Sales Order: the SO items are invoiced through
        # the Sales Order itself, so the WO invoice is ONLY the
        # approved additional services (the difference) — never the
        # SO items again (Osama, 2026-11-30). If there is no approved
        # additional service, there is nothing to invoice from the
        # WO and make_invoice throws below ("no remaining items");
        # close with Close Without Invoice instead.
        order = frappe.get_doc("Sales Order", work.sales_order)
        order.check_permission("read")
        invoice = frappe.get_doc({
            "doctype": "Sales Invoice",
            "customer": work.customer,
            "company": order.company,
        })
    elif work.installation_job_type in ("External Installation", "External Maintenance"):
        if frappe.db.exists("Sales Invoice", {
            "custom_installation_work_order": work.name, "docstatus": 1,
        }):
            frappe.throw(_("This external work order already has a submitted invoice."))
        invoice = frappe.get_doc({
            "doctype": "Sales Invoice",
            "customer": work.customer,
            "company": work.company
            or frappe.defaults.get_user_default("Company")
            or frappe.db.get_single_value("Global Defaults", "default_company"),
        })
        # The main service item is billed once. If the same service
        # was also added as a manual additional-service row, that
        # priced row below is the billable line - appending the main
        # item too produced a duplicate zero-priced line (owner,
        # 2026-12-15, ACC-SINV-2026-00002).
        manual_items = {
            row.service_item
            for row in work.get("additional_services", [])
            if row.get("source") != "Sales Order" and row.get("service_item")
            and (row.get("qty") or 0) > 0
        }
        if work.service_item not in manual_items:
            price_list, currency = price_context(work)
            rate = service_price(
                work.service_item, work.customer, price_list, currency
            )
            invoice.append("items", {
                "item_code": work.service_item, "qty": 1,
                "rate": rate or 0,
            })
    else:
        frappe.throw(_("Set the work order type before billing."))

    # Only manually added services are invoiced here. Rows from the
    # Sales Order (source "Sales Order") are already on the order's own
    # invoice — invoicing them again would charge the customer twice
    # for the same service. A manual service the supervisor added with
    # a price is invoiced (Osama, 2026-12-01) — the supervisor entering
    # it with a price is the approval.
    price_list, currency = price_context(work)
    for row in work.get("additional_services", []):
        if row.get("source") == "Sales Order":
            continue
        if not row.get("service_item") or not (row.get("qty") or 0) > 0:
            continue
        if not frappe.db.exists("Sales Invoice Item", {
            "custom_installation_service_row": row.name, "docstatus": 1,
        }):
            # A zero rate on the row is filled from the price list,
            # never billed as a zero line when a price exists.
            rate = flt(row.unit_rate)
            if not rate:
                rate = service_price(
                    row.service_item, work.customer, price_list, currency
                ) or 0
            invoice.append("items", {
                "item_code": row.service_item, "qty": row.qty,
                "custom_installation_service_row": row.name,
                "rate": rate,
            })
    if not invoice.items:
        frappe.throw(_("There are no remaining items to invoice."))
    invoice.custom_installation_work_order = work.name
    invoice.update_stock = 0
    invoice.run_method("set_missing_values")
    approved = {row.name: row for row in work.additional_services
                if row.get("source") != "Sales Order"}
    for item in invoice.items:
        service = approved.get(item.get("custom_installation_service_row"))
        if service and service.currency:
            if service.currency != invoice.currency:
                frappe.throw(_("The approved service price currency must match the invoice."))
            # Keep the effective rate computed above (row rate, or
            # price-list fill when the row rate was zero).
            item.price_list_rate = item.rate
    invoice.run_method("calculate_taxes_and_totals")
    # "Create Invoice Draft" must create the draft, not only open an
    # unsaved form the user can lose by navigating away (owner,
    # 2026-12-15). Insert as Draft (docstatus 0), link it on the work
    # order, and return the saved document; the Sales Invoice insert
    # hook records the activity log event. Never submit here.
    invoice.insert()
    work.db_set("sales_invoice", invoice.name, update_modified=False)
    return invoice


def validate_invoice(doc, method=None):
    name = doc.get("custom_installation_work_order")
    if not name or doc.get("is_return"):
        return
    frappe.db.get_value("Installation Work Order", name, "name", for_update=True)
    work = frappe.get_doc("Installation Work Order", name)
    if work.customer != doc.customer or work.status == "Cancelled":
        frappe.throw(_("Invoice customer must match an active installation work order."))
    if not work.get("work_approved"):
        frappe.throw(_("Approve the work before billing."))
    if work.installation_job_type in ("External Installation", "External Maintenance"):
        if frappe.db.get_value("Sales Invoice", {
            "custom_installation_work_order": name,
            "docstatus": 1,
            "is_return": 0,
            "name": ["!=", doc.name],
        }, "name", for_update=True):
            frappe.throw(_("This external work order already has a submitted invoice."))
    approved = {row.name: row for row in work.get("additional_services", [])
                if row.get("source") != "Sales Order"}
    used = set()
    for item in doc.items:
        if (not doc.update_stock and not item.sales_order
                and item.get("custom_bundle_parent") and str(item.item_name or "").startswith("\u21b3")
                and (item.rate or item.amount)):
            frappe.throw(_("A bundled component has an extra charge. Review the draft before submitting."))
        row_name = item.get("custom_installation_service_row")
        if not row_name:
            continue
        row = approved.get(row_name)
        if not row or row_name in used or item.item_code != row.service_item or item.qty != row.qty:
            frappe.throw(_("Invoice extra services must match an approved service row once."))
        used.add(row_name)
        if frappe.db.get_value("Sales Invoice Item", {
            "custom_installation_service_row": row_name, "docstatus": 1,
            "parent": ["!=", doc.name],
        }, "name", for_update=True):
            frappe.throw(_("This extra service has already been invoiced."))


def on_invoice_trash(doc, method=None):
    """Deleting the linked draft re-enables draft creation."""
    work_order = doc.get("custom_installation_work_order")
    if work_order and frappe.db.get_value(
        "Installation Work Order", work_order, "sales_invoice"
    ) == doc.name:
        frappe.db.set_value(
            "Installation Work Order", work_order, "sales_invoice", None,
            update_modified=False,
        )
