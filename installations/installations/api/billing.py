import frappe
from frappe import _


@frappe.whitelist()
def make_invoice(source_name):
    work = frappe.get_doc("Installation Work Order", source_name)
    work.check_permission("read")
    frappe.has_permission("Sales Invoice", "create", throw=True)
    if work.status == "Cancelled":
        frappe.throw(_("A cancelled work order cannot be billed."))
    if not work.get("work_approved"):
        frappe.throw(_("Approve the work before billing."))
    existing = frappe.get_list("Sales Invoice", filters={
        "custom_installation_work_order": work.name, "docstatus": 0,
    }, pluck="name", limit_page_length=1)
    if existing:
        invoice = frappe.get_doc("Sales Invoice", existing[0])
        invoice.check_permission("read")
        return invoice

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
            "company": frappe.defaults.get_user_default("Company") or frappe.db.get_single_value(
                "Global Defaults", "default_company"
            ),
        })
        invoice.append("items", {"item_code": work.service_item, "qty": 1})
    else:
        frappe.throw(_("Set the work order type before billing."))

    # Only manually added services are invoiced here. Rows from the
    # Sales Order (source "Sales Order") are already on the order's own
    # invoice — invoicing them again would charge the customer twice
    # for the same service. A manual service the supervisor added with
    # a price is invoiced (Osama, 2026-12-01) — the supervisor entering
    # it with a price is the approval.
    for row in work.get("additional_services", []):
        if row.get("source") == "Sales Order":
            continue
        if not frappe.db.exists("Sales Invoice Item", {
            "custom_installation_service_row": row.name, "docstatus": 1,
        }):
            invoice.append("items", {
                "item_code": row.service_item, "qty": row.qty,
                "custom_installation_service_row": row.name,
                "rate": row.unit_rate,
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
            item.price_list_rate = service.unit_rate
            item.rate = service.unit_rate
    invoice.run_method("calculate_taxes_and_totals")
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
                and (item.get("custom_bundle_parent") or item.get("haier_bundle_parent")) and str(item.item_name or "").startswith("\u21b3")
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
