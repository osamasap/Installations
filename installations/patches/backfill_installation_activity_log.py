"""Backfill the Installation Activity Log from existing history.

Reconstructs, for work orders that predate the log: the opening
(creation + owner), status transitions, approvals, team additions,
collection rows and reschedules from the Version history, and invoice
drafts from linked Sales Invoices. Every reconstructed row is marked
source = "History reconstruction" so it is never confused with a live
entry. Idempotent: a row with the same work order, action and event
time is not written twice. Version diffs store select values in the
acting user's language, so status values are mapped back through the
translation table instead of hardcoding any language.
"""

import json
from datetime import timedelta

import frappe
from frappe.utils import flt, get_datetime

from installations.installations.api.activity_log import log_activity

STATUSES = (
    "Open",
    "Assigned",
    "In Progress",
    "Done - Pending Approval",
    "Closed",
    "Cancelled",
)


def _reverse_status_map():
    mapping = {status: status for status in STATUSES}
    try:
        from frappe.translate import get_all_translations

        for lang in ("ar",):
            for source, translated in (get_all_translations(lang) or {}).items():
                if source in STATUSES and translated:
                    mapping[translated] = source
    except Exception:
        pass
    return mapping


def _exists(work_order, action, event_time):
    return frappe.db.exists(
        "Installation Activity Log",
        {
            "work_order": work_order,
            "action": action,
            "event_time": get_datetime(event_time),
        },
    )


def _write(work, action, event_time, actor, details=None):
    if _exists(work.name, action, event_time):
        return False
    log_activity(
        work.name,
        action,
        details=details,
        actor=actor,
        event_time=event_time,
        source="History reconstruction",
        customer=work.customer,
        company=work.get("company"),
    )
    return True


def _status_action(old, new, work):
    if new == "Assigned":
        return "Team Assigned"
    if new == "In Progress":
        if old == "Done - Pending Approval":
            return "Work Returned"
        if old in ("Closed", "Cancelled"):
            return "Work Order Reopened"
        return "Work Started"
    if new == "Done - Pending Approval":
        return "Work Finished"
    if new == "Closed":
        return (
            "Closed Without Invoice"
            if work.get("close_without_invoice")
            else "Work Order Closed"
        )
    if new == "Cancelled":
        return "Work Order Cancelled"
    return "Status Changed"


def execute():
    if not frappe.db.exists("DocType", "Installation Activity Log"):
        return
    status_map = _reverse_status_map()
    orders = frappe.get_all(
        "Installation Work Order",
        fields=[
            "name",
            "customer",
            "company",
            "owner",
            "creation",
            "sales_order",
            "close_without_invoice",
        ],
        order_by="creation asc",
    )
    for work in orders:
        details = (
            "Sales Order {0}".format(work.sales_order)
            if work.sales_order
            else None
        )
        _write(work, "Work Order Opened", work.creation, work.owner, details)

        versions = frappe.get_all(
            "Version",
            filters={
                "ref_doctype": "Installation Work Order",
                "docname": work.name,
            },
            fields=["owner", "creation", "data"],
            order_by="creation asc",
        )
        last_status_event = {}
        for version in versions:
            try:
                data = json.loads(version.data or "{}")
            except Exception:
                continue
            for change in data.get("changed") or []:
                if len(change) < 3:
                    continue
                field, old, new = change[0], change[1], change[2]
                if field == "status":
                    old_status = status_map.get(old)
                    new_status = status_map.get(new)
                    if not new_status or old_status == new_status:
                        continue
                    action = _status_action(old_status, new_status, work)
                    # Workflow saves can emit the same transition twice
                    # within milliseconds; keep one honest entry.
                    previous_at = last_status_event.get(action)
                    if previous_at and (
                        get_datetime(version.creation) - previous_at
                        < timedelta(seconds=10)
                    ):
                        continue
                    last_status_event[action] = get_datetime(version.creation)
                    _write(work, action, version.creation, version.owner)
                elif field == "work_approved" and str(new) in (
                    "1",
                    "Yes",
                    "True",
                ):
                    _write(work, "Work Approved", version.creation, version.owner)
                elif field == "scheduled_date" and old and new:
                    _write(
                        work,
                        "Work Order Rescheduled",
                        version.creation,
                        version.owner,
                        "{0} -> {1}".format(old, new),
                    )
            for added in data.get("added") or []:
                if len(added) < 2 or not isinstance(added[1], dict):
                    continue
                field, row = added[0], added[1]
                if field == "collections":
                    collector = row.get("collector")
                    collector_name = (
                        frappe.db.get_value(
                            "Employee", collector, "employee_name"
                        )
                        or collector
                    )
                    _write(
                        work,
                        "Collection Recorded",
                        version.creation,
                        version.owner,
                        "{0} collected {1} via {2}".format(
                            collector_name,
                            flt(row.get("amount")),
                            row.get("mode_of_payment"),
                        ),
                    )
                elif field == "team":
                    names = []
                    for slot in ("technician", "driver", "assistant"):
                        employee = row.get(slot)
                        if employee:
                            names.append(
                                frappe.db.get_value(
                                    "Employee", employee, "employee_name"
                                )
                                or employee
                            )
                    if names:
                        _write(
                            work,
                            "Team Assigned",
                            version.creation,
                            version.owner,
                            ", ".join(names),
                        )

        invoices = frappe.get_all(
            "Sales Invoice",
            filters={"custom_installation_work_order": work.name},
            fields=["name", "owner", "creation", "grand_total"],
            order_by="creation asc",
        )
        for invoice in invoices:
            _write(
                work,
                "Invoice Draft Created",
                invoice.creation,
                invoice.owner,
                "Sales Invoice {0}: {1}".format(
                    invoice.name, flt(invoice.grand_total)
                ),
            )
