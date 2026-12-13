"""Installation Activity Log: who did what, and when (Osama, 2026-12-13).

Every work-order action is recorded automatically by doc-event hooks
into the immutable, view-only Installation Activity Log: opened,
assigned, started, collection recorded, finished, returned, approved,
invoice draft created, closed, closed without invoice, cancelled,
reopened and rescheduled. The actor is the session user; automatic
events with no real user are marked as system events. Entries are
created only here, with the ``in_installation_activity_log`` flag —
the DocType controller rejects every other create/edit/delete.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, now_datetime

ACTIONS = (
    "Work Order Opened",
    "Team Assigned",
    "Work Started",
    "Collection Recorded",
    "Collection Updated",
    "Collection Removed",
    "Work Finished",
    "Work Returned",
    "Work Approved",
    "Invoice Draft Created",
    "Work Order Closed",
    "Closed Without Invoice",
    "Work Order Cancelled",
    "Work Order Reopened",
    "Work Order Rescheduled",
    "Status Changed",
)

MANAGER_ROLES = frozenset(("System Manager", "Installation Manager"))


def _actor_employee(user):
    if not user or user in ("Administrator", "Guest"):
        return None, None
    row = frappe.db.get_value(
        "Employee",
        {"user_id": user},
        ["name", "employee_name"],
        as_dict=True,
    )
    if not row:
        return None, None
    return row.name, row.employee_name


def log_activity(
    work_order,
    action,
    details=None,
    actor=None,
    event_time=None,
    source="Live",
    customer=None,
    company=None,
):
    """Write one immutable log entry. Never breaks the caller's save."""
    if not frappe.db.exists("DocType", "Installation Activity Log"):
        return None
    actor = actor or frappe.session.user
    is_system = not actor or actor == "Guest"
    # One assignment, one row: saving an Open order with a team logs
    # the team change, then auto-assign saves again and logs the
    # Open -> Assigned transition with identical actor/details a
    # fraction of a second later. Skip an identical consecutive
    # Team Assigned entry inside a short window; a genuine later
    # re-assignment (different team, or after any other event, or
    # outside the window) still logs.
    if action == "Team Assigned" and source == "Live":
        latest = frappe.db.get_value(
            "Installation Activity Log",
            {"work_order": work_order},
            ["name", "action", "actor", "details", "event_time"],
            as_dict=True,
            order_by="creation desc",
        )
        if (
            latest
            and latest.action == action
            and (latest.actor or None) == (None if is_system else actor)
            and (latest.details or None) == (details or None)
            and latest.event_time
            and abs(
                (
                    (get_datetime(event_time) if event_time else now_datetime())
                    - get_datetime(latest.event_time)
                ).total_seconds()
            )
            <= 10
        ):
            return latest.name
    employee, employee_name = (None, None) if is_system else _actor_employee(actor)
    actor_name = None
    if not is_system:
        actor_name = (
            employee_name
            or frappe.db.get_value("User", actor, "full_name")
            or actor
        )
    entry = frappe.get_doc(
        {
            "doctype": "Installation Activity Log",
            "event_time": get_datetime(event_time) if event_time else now_datetime(),
            "work_order": work_order,
            "customer": customer,
            "action": action,
            "actor": None if is_system else actor,
            "actor_name": actor_name,
            "employee": employee,
            "employee_name": employee_name,
            "actor_type": "System" if is_system else "User",
            "details": details,
            "source": source,
            "company": company,
        }
    )
    frappe.db.savepoint("installation_activity_log")
    try:
        frappe.flags.in_installation_activity_log = True
        entry.insert(ignore_permissions=True)
    except Exception:
        frappe.db.rollback(save_point="installation_activity_log")
        frappe.log_error(
            "Installation activity log write failed", "Installations"
        )
        return None
    finally:
        frappe.flags.in_installation_activity_log = False
    return entry.name


def _team_label(work):
    from installations.installations.doctype.installation_work_order.installation_work_order import (
        team_assignments,
    )

    parts = [
        "{0} ({1})".format(row.employee_name, _(row.role))
        for row in team_assignments(work)
    ]
    return ", ".join(parts)


def _log(doc, action, details=None):
    return log_activity(
        doc.name,
        action,
        details=details,
        customer=doc.get("customer"),
        company=doc.get("company"),
    )


def on_work_order_insert(doc, method=None):
    if frappe.flags.get("in_migrate") or frappe.flags.get("in_patch"):
        return
    details = []
    if doc.get("sales_order"):
        details.append(_("Sales Order {0}").format(doc.sales_order))
    team = _team_label(doc)
    if team:
        details.append(team)
    _log(doc, "Work Order Opened", "; ".join(details) or None)


def _status_action(previous, doc):
    old, new = previous.get("status"), doc.get("status")
    if old == new:
        return None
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
            if doc.get("close_without_invoice")
            else "Work Order Closed"
        )
    if new == "Cancelled":
        return "Work Order Cancelled"
    return "Status Changed"


def on_work_order_update(doc, method=None):
    if frappe.flags.get("in_migrate") or frappe.flags.get("in_patch"):
        return
    previous = doc.get_doc_before_save()
    if not previous:
        return

    action = _status_action(previous, doc)
    if action == "Team Assigned":
        _log(doc, action, _team_label(doc) or None)
    elif action == "Status Changed":
        _log(
            doc,
            action,
            "{0} -> {1}".format(
                _(previous.get("status") or ""), _(doc.get("status") or "")
            ),
        )
    elif action:
        _log(doc, action)

    if not previous.get("work_approved") and doc.get("work_approved"):
        _log(doc, "Work Approved")

    # Team changes that are not the assignment transition itself.
    from installations.installations.doctype.installation_work_order.installation_work_order import (
        team_assignments,
    )

    before = {row.employee: row for row in team_assignments(previous)}
    after = {row.employee: row for row in team_assignments(doc)}
    # Saving an Open order with a team auto-assigns it in the same
    # request (auto_assign_on_team_save -> apply_workflow -> second
    # save), and that second save logs the assignment transition.
    # Logging the team change here too duplicated the row, so skip
    # it when auto-assign is about to fire.
    auto_assign_pending = (
        previous.get("status") == "Open"
        and doc.get("status") == "Open"
        and bool(after)
    )
    if (
        set(before) != set(after)
        and action != "Team Assigned"
        and not auto_assign_pending
    ):
        _log(doc, "Team Assigned", _team_label(doc) or None)

    # Collections: new, amount-changed and removed rows.
    # Same-type collections aggregate on one row (2026-12-14), but the
    # log still records each collection EVENT with its own amount:
    # record_collection / the row merge hand the event over on the
    # doc, and the aggregated row's amount increase is then not
    # logged again as an update. Rows merged away are not removals.
    collection_events = []
    if getattr(doc, "_collection_event", None):
        collection_events.append(doc._collection_event)
    collection_events.extend(getattr(doc, "_merged_collection_events", []) or [])
    merged_row_names = getattr(doc, "_merged_collection_row_names", set()) or set()
    merged_targets = getattr(doc, "_merged_collection_targets", set()) or set()
    event_targets = {event.get("row_name") for event in collection_events}
    old_rows = {row.name: row for row in previous.get("collections") or []}
    new_rows = {row.name: row for row in doc.get("collections") or []}
    for name, row in new_rows.items():
        collector_name = (
            frappe.db.get_value("Employee", row.collector, "employee_name")
            or row.collector
        )
        old = old_rows.get(name)
        if old is None:
            _log(
                doc,
                "Collection Recorded",
                _("{0} collected {1} via {2}").format(
                    collector_name, flt(row.amount), row.mode_of_payment
                ),
            )
        elif flt(old.amount) != flt(row.amount):
            if name in event_targets or name in merged_targets:
                continue
            _log(
                doc,
                "Collection Updated",
                _("{0}: {1} -> {2} via {3}").format(
                    collector_name,
                    flt(old.amount),
                    flt(row.amount),
                    row.mode_of_payment,
                ),
            )
    for name, row in old_rows.items():
        if name not in new_rows and name not in merged_row_names:
            collector_name = (
                frappe.db.get_value("Employee", row.collector, "employee_name")
                or row.collector
            )
            _log(
                doc,
                "Collection Removed",
                _("{0}: {1} via {2}").format(
                    collector_name, flt(row.amount), row.mode_of_payment
                ),
            )

    for event in collection_events:
        collector_name = (
            frappe.db.get_value("Employee", event.get("collector"), "employee_name")
            or event.get("collector")
        )
        _log(
            doc,
            "Collection Recorded",
            _("{0} collected {1} via {2}").format(
                collector_name,
                flt(event.get("amount")),
                event.get("mode_of_payment"),
            ),
        )

    # Reschedule: date or start time moved by hand or by drag.
    old_when = (
        str(previous.get("scheduled_date") or ""),
        str(previous.get("scheduled_start_time") or ""),
    )
    new_when = (
        str(doc.get("scheduled_date") or ""),
        str(doc.get("scheduled_start_time") or ""),
    )
    date_moved = old_when[0] and new_when[0] and old_when[0] != new_when[0]
    time_moved = old_when[1] and new_when[1] and old_when[1] != new_when[1]
    if date_moved or time_moved:
        _log(
            doc,
            "Work Order Rescheduled",
            "{0} {1} -> {2} {3}".format(
                old_when[0], old_when[1][:5], new_when[0], new_when[1][:5]
            ),
        )


def on_sales_invoice_insert(doc, method=None):
    if frappe.flags.get("in_migrate") or frappe.flags.get("in_patch"):
        return
    work_order = doc.get("custom_installation_work_order")
    if not work_order or doc.get("docstatus") != 0:
        return
    customer = frappe.db.get_value(
        "Installation Work Order", work_order, "customer"
    )
    log_activity(
        work_order,
        "Invoice Draft Created",
        details=_("Sales Invoice {0}: {1}").format(
            doc.name, flt(doc.get("grand_total"))
        ),
        customer=customer or doc.get("customer"),
        company=doc.get("company"),
    )


@frappe.whitelist()
def get_activity_log_report(
    from_date=None,
    to_date=None,
    work_order=None,
    user=None,
    action=None,
    start=0,
    limit=100,
):
    """View-only department log for manager/supervisor, newest first."""
    roles = set(frappe.get_roles())
    if frappe.session.user != "Administrator" and not roles & MANAGER_ROLES:
        frappe.throw(
            _("Only installation managers can view these reports."),
            frappe.PermissionError,
        )
    filters = {}
    if from_date and to_date:
        filters["event_time"] = [
            "between",
            ["{0} 00:00:00".format(from_date), "{0} 23:59:59".format(to_date)],
        ]
    elif from_date:
        filters["event_time"] = [">=", "{0} 00:00:00".format(from_date)]
    elif to_date:
        filters["event_time"] = ["<=", "{0} 23:59:59".format(to_date)]
    if work_order:
        filters["work_order"] = ["like", "%{0}%".format(work_order)]
    if user:
        filters["actor"] = user
    if action:
        filters["action"] = action
    limit = min(max(cint(limit) or 100, 1), 500)
    start = max(cint(start), 0)
    rows = frappe.get_all(
        "Installation Activity Log",
        filters=filters,
        fields=[
            "name",
            "event_time",
            "work_order",
            "customer",
            "action",
            "actor",
            "actor_name",
            "employee_name",
            "actor_type",
            "details",
            "source",
        ],
        order_by="event_time desc, creation desc",
        limit_start=start,
        limit_page_length=limit,
    )
    for row in rows:
        row.event_time = str(row.event_time)
    users = frappe.get_all(
        "Installation Activity Log",
        filters={"actor": ["is", "set"]},
        fields=["actor", "actor_name"],
        distinct=True,
        order_by="actor_name asc",
    )
    return {
        "rows": rows,
        "total": frappe.db.count("Installation Activity Log", filters),
        "actions": list(ACTIONS),
        "users": users,
        "start": start,
        "limit": limit,
    }
