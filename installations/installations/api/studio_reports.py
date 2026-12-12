"""Read-only aggregation methods for the Studio report pages.

All methods are whitelisted and manager-only (Administrator, System
Manager, or Installation Manager — the same gate as the Desk
management reports). They aggregate from the Installation Work Order
and its child tables. Nothing here writes or changes any data.

Date filter: every method takes optional from_date / to_date and
filters on the Work Order's Scheduled Date, because Execution Date is
almost never filled (1 of 35 orders). When a date bound is given, a
Work Order with a NULL Scheduled Date cannot be placed in the range
and is excluded; with no date filter, NULL-dated orders are included.

Commission: Reports 1 and 2 carry a `commission` field that is always
0 for now — a placeholder. The user will supply the commission
formula later; nothing here invents one. The Execution Quantities
child table already has a `commission_rate` per team member, which is
the likely source of the future calculation.
"""

import json

import frappe
from frappe.utils import cint, flt, getdate

from installations.installations.api.schedule_access import (
    _is_manager,
    get_allowed_work_order_names,
)
from installations.installations.setup import config as _installations_config


def _currency():
    return _installations_config.company_currency()

DONE_STATUSES = ("Done - Pending Approval", "Closed")
ALL_STATUSES = (
    "Open",
    "Assigned",
    "In Progress",
    "Done - Pending Approval",
    "Closed",
    "Cancelled",
)
# Status values as they appear in the Version log (Arabic display values).
DONE_AR = "تم - بانتظار الاعتماد"
CLOSED_AR = "مغلق"


def _require_manager():
    if not _is_manager(frappe.session.user):
        frappe.throw(
            frappe._("Only installation managers can view these reports."),
            frappe.PermissionError,
        )


def _parse_date(value):
    if not value:
        return None
    try:
        return getdate(value)
    except Exception:
        return None


def _in_range(scheduled, from_date, to_date):
    """True when a Scheduled Date falls inside the (optional) range.

    With no date bounds, every order matches (including NULL dates).
    With a bound, a NULL date cannot be placed and does not match.
    """
    if from_date is None and to_date is None:
        return True
    if scheduled is None:
        return False
    if from_date and scheduled < from_date:
        return False
    if to_date and scheduled > to_date:
        return False
    return True


def _member_name(member_id, cache):
    """Authoritative display name for a Team Member id (cached)."""
    if member_id in cache:
        return cache[member_id]
    name = frappe.db.get_value("Installation Team Member", member_id, "member_name")
    cache[member_id] = name or member_id
    return cache[member_id]


def _member_role(member_id, cache):
    """Role (Technician / Driver / Assistant) of a Team Member id."""
    if member_id in cache:
        return cache[member_id]
    role = frappe.db.get_value("Installation Team Member", member_id, "role")
    cache[member_id] = role or ""
    return cache[member_id]


def _team_people(wo_name):
    """Distinct technicians and drivers on a Work Order.

    Returns (technicians, drivers) — each a dict {member_id: member_name}
    collected across ALL team rows, deduplicated, NULLs ignored. A Work
    Order can have several team rows (and an empty row), so the distinct
    set matters: a person on two rows of the same order is credited once.
    """
    rows = frappe.db.sql(
        """
        SELECT technician, technician_name, driver, driver_name
        FROM `tabInstallation Work Order Team`
        WHERE parent=%s AND parenttype='Installation Work Order'
        """,
        (wo_name,),
        as_dict=True,
    )
    techs = {}
    drivers = {}
    for r in rows:
        if r.get("technician"):
            techs[r["technician"]] = r.get("technician_name") or r["technician"]
        if r.get("driver"):
            drivers[r["driver"]] = r.get("driver_name") or r["driver"]
    return techs, drivers


def _finished_orders(from_date, to_date):
    """Done - Pending Approval / Closed Work Orders in the date range.

    Returns a list of dicts with name, status, scheduled_date,
    installation_job_type, customer, sales_order, service_item.
    """
    rows = frappe.db.sql(
        """
        SELECT name, status, scheduled_date, installation_job_type,
               customer, sales_order, service_item
        FROM `tabInstallation Work Order`
        WHERE status IN ('Done - Pending Approval', 'Closed')
        ORDER BY scheduled_date, name
        """,
        as_dict=True,
    )
    out = []
    for r in rows:
        sched = r.get("scheduled_date")
        if sched is not None:
            try:
                sched = getdate(sched)
            except Exception:
                sched = None
        if _in_range(sched, from_date, to_date):
            r["scheduled_date"] = str(sched) if sched else None
            out.append(r)
    return out


def _bundle_types(wo_name):
    """Distinct bundle items (bundle_item) on a Work Order, from its
    Bundle Components. Empty list when the order installs no bundle."""
    rows = frappe.db.sql(
        """
        SELECT DISTINCT bundle_item
        FROM `tabInstallation Bundle Component`
        WHERE parent=%s AND parenttype='Installation Work Order'
          AND bundle_item IS NOT NULL AND bundle_item != ''
        """,
        (wo_name,),
        as_dict=True,
    )
    return [r["bundle_item"] for r in rows]


def _pivot(people_counts, columns):
    """Shape a {(member, role): {column: count}} map into the pivot the
    pages render: rows sorted by total desc, a totals row, and a
    Commission column left at 0 (placeholder — formula comes later).
    """
    name_cache = {}
    rows = []
    totals = {c: 0 for c in columns}
    grand = 0
    for (member, role), counts in people_counts.items():
        total = sum(counts.get(c, 0) for c in columns)
        rows.append(
            {
                "member": member,
                "member_name": _member_name(member, name_cache),
                "role": role,
                "counts": {c: counts.get(c, 0) for c in columns},
                "total": total,
                "commission": 0,
            }
        )
        for c in columns:
            totals[c] += counts.get(c, 0)
        grand += total
    rows.sort(key=lambda r: (-r["total"], r["member_name"] or ""))
    totals["total"] = grand
    return {"columns": columns, "rows": rows, "totals": totals, "currency": _currency()}


@frappe.whitelist()
def get_bundles_report(from_date=None, to_date=None):
    """Report 1 — Bundles per technician/driver (pivot).

    A bundle is a Work Order that installs a bundle (Haier 1.5 HP or
    Carrier 2.5 HP), identified by the Work Order having Bundle
    Components; the type is the bundle_item. Only Done - Pending
    Approval / Closed orders. The technician AND the driver on the
    order each get credit for its bundle(s). Date filter on Scheduled
    Date. Commission is a 0 placeholder.
    """
    _require_manager()
    fd = _parse_date(from_date)
    td = _parse_date(to_date)
    orders = _finished_orders(fd, td)
    people = {}
    columns = set()
    for wo in orders:
        types = _bundle_types(wo["name"])
        if not types:
            continue
        techs, drivers = _team_people(wo["name"])
        persons = [("Technician", m) for m in techs] + [("Driver", m) for m in drivers]
        for bundle_type in types:
            columns.add(bundle_type)
            for role, member in persons:
                key = (member, role)
                bucket = people.setdefault(key, {})
                bucket[bundle_type] = bucket.get(bundle_type, 0) + 1
    return _pivot(people, sorted(columns))


def _team_people_all(wo_name):
    """Distinct team members on a Work Order, any role column.

    Returns a set of member ids across Technician, Driver and
    Assistant columns, deduplicated — a person on two rows (or two
    columns) of the same order is credited once.
    """
    rows = frappe.db.sql(
        """
        SELECT technician, driver, assistant
        FROM `tabInstallation Work Order Team`
        WHERE parent=%s AND parenttype='Installation Work Order'
        """,
        (wo_name,),
        as_dict=True,
    )
    people = set()
    for r in rows:
        for col in ("technician", "driver", "assistant"):
            if r.get(col):
                people.add(r[col])
    return people


@frappe.whitelist()
def get_installations_by_person():
    """Hub chart — total finished bundle installations per person.

    One total per person (technician, driver AND assistant). An
    installation is one bundle installed on a finished Work Order
    (Done - Pending Approval or Closed) — the same counting as the
    Bundles report: each bundle type on the order counts once, so an
    order installing two bundles (e.g. WO-2026-00053, Carrier + Haier)
    counts twice. A person in the Team table in ANY role column gets
    credit. All-time totals (the hub page has no date filter).
    Manager-only, like the other report methods.
    """
    _require_manager()
    orders = _finished_orders(None, None)
    totals = {}
    for wo in orders:
        types = _bundle_types(wo["name"])
        if not types:
            continue
        people = _team_people_all(wo["name"])
        for bundle_type in types:
            for member in people:
                totals[member] = totals.get(member, 0) + 1
    name_cache = {}
    role_cache = {}
    rows = [
        {
            "member": m,
            "member_name": _member_name(m, name_cache),
            "role": _member_role(m, role_cache),
            "total": total,
        }
        for m, total in totals.items()
    ]
    rows.sort(key=lambda r: (-r["total"], r["member_name"] or ""))
    return {"rows": rows, "total": sum(totals.values()), "currency": _currency()}


@frappe.whitelist()
def get_maintenance_report(from_date=None, to_date=None):
    """Report 2 — Maintenance services per technician/driver (pivot).

    Maintenance = Work Orders with Job Type External Maintenance PLUS
    the Additional Services the supervisor adds. Each maintenance
    instance is one (Work Order, service_item) pair, so an External
    Maintenance order whose main service is also recorded as an
    Additional Service row is counted once, not twice. Only Done -
    Pending Approval / Closed orders. The technician AND the driver on
    the order each get credit. Date filter on Scheduled Date.
    Commission is a 0 placeholder.
    """
    _require_manager()
    fd = _parse_date(from_date)
    td = _parse_date(to_date)
    orders = _finished_orders(fd, td)
    people = {}
    columns = set()
    for wo in orders:
        pairs = set()
        # External Maintenance order: its own main service.
        if wo.get("installation_job_type") == "External Maintenance" and wo.get("service_item"):
            pairs.add(wo["service_item"])
        # Additional Service rows on the order.
        svc_rows = frappe.db.sql(
            """
            SELECT DISTINCT service_item
            FROM `tabInstallation Additional Service`
            WHERE parent=%s AND parenttype='Installation Work Order'
              AND service_item IS NOT NULL AND service_item != ''
            """,
            (wo["name"],),
            as_dict=True,
        )
        for r in svc_rows:
            pairs.add(r["service_item"])
        if not pairs:
            continue
        techs, drivers = _team_people(wo["name"])
        persons = [("Technician", m) for m in techs] + [("Driver", m) for m in drivers]
        for service in pairs:
            columns.add(service)
            for role, member in persons:
                key = (member, role)
                bucket = people.setdefault(key, {})
                bucket[service] = bucket.get(service, 0) + 1
    return _pivot(people, sorted(columns))


@frappe.whitelist()
def get_collections_report(from_date=None, to_date=None):
    """Report 3 — Collections per technician/driver.

    Per person: total collected, broken down by mode of payment. The
    date filter is on the parent Work Order's Scheduled Date (a
    Collections row has no date of its own). Only Done - Pending
    Approval / Closed orders are counted, so the summary compares the
    amount to collect with the amount received over the same finished
    orders: amount_to_collect is the sum of visit_summary's
    amount_to_collect over the finished orders in range (None values
    excluded), and amount_received is the sum of the Collections rows
    on those same orders.
    """
    _require_manager()
    fd = _parse_date(from_date)
    td = _parse_date(to_date)
    from installations.installations.api.visit_summary import visit_summary

    name_cache = {}
    role_cache = {}
    modes = set()
    people = {}
    total_by_mode = {}
    total_received = 0
    orders = _finished_orders(fd, td)
    order_names = {wo["name"] for wo in orders}
    amount_to_collect = 0
    for wo in orders:
        try:
            doc = frappe.get_doc("Installation Work Order", wo["name"])
            summary = visit_summary(doc)
        except Exception:
            continue
        due = summary.get("amount_to_collect")
        if due is not None:
            amount_to_collect += flt(due)
    coll_rows = frappe.db.sql(
        """
        SELECT c.parent, c.collector, c.amount, c.mode_of_payment, wo.scheduled_date
        FROM `tabInstallation Work Order Collection` c
        JOIN `tabInstallation Work Order` wo ON wo.name = c.parent
        WHERE wo.status IN ('Done - Pending Approval', 'Closed')
        """,
        as_dict=True,
    )
    for row in coll_rows:
        sched = row.get("scheduled_date")
        if sched is not None:
            try:
                sched = getdate(sched)
            except Exception:
                sched = None
        if not _in_range(sched, fd, td):
            continue
        collector = row.get("collector")
        if not collector:
            continue
        amount = flt(row.get("amount"))
        mode = row.get("mode_of_payment") or ""
        modes.add(mode)
        role = _member_role(collector, role_cache)
        key = (collector, role)
        bucket = people.setdefault(key, {"by_mode": {}, "total": 0})
        bucket["by_mode"][mode] = bucket["by_mode"].get(mode, 0) + amount
        bucket["total"] += amount
        total_by_mode[mode] = total_by_mode.get(mode, 0) + amount
        total_received += amount
    rows = []
    for (member, role), bucket in people.items():
        rows.append(
            {
                "member": member,
                "member_name": _member_name(member, name_cache),
                "role": role,
                "by_mode": {m: bucket["by_mode"].get(m, 0) for m in sorted(modes)},
                "total": bucket["total"],
            }
        )
    rows.sort(key=lambda r: (-r["total"], r["member_name"] or ""))
    return {
        "modes": sorted(modes),
        "rows": rows,
        "totals": {"by_mode": {m: total_by_mode.get(m, 0) for m in sorted(modes)}, "total": total_received},
        "summary": {
            "amount_to_collect": amount_to_collect,
            "amount_received": total_received,
        },
        "currency": _currency(),
        "orders_in_range": len(order_names),
    }


@frappe.whitelist()
def get_status_report(from_date=None, to_date=None):
    """Report 4 — Work Orders by status, plus the overdue list.

    Counts by status over the date range (filter on Scheduled Date;
    orders with a NULL date are counted only when no date filter is
    given). Overdue = Scheduled Date in the past AND status not
    Closed/Cancelled; the overdue list respects the same date filter
    and is sorted by most overdue first.
    """
    _require_manager()
    fd = _parse_date(from_date)
    td = _parse_date(to_date)
    rows = frappe.db.sql(
        """
        SELECT name, status, scheduled_date, customer
        FROM `tabInstallation Work Order`
        ORDER BY scheduled_date, name
        """,
        as_dict=True,
    )
    counts = {s: 0 for s in ALL_STATUSES}
    overdue = []
    today = getdate()
    for r in rows:
        sched = r.get("scheduled_date")
        if sched is not None:
            try:
                sched = getdate(sched)
            except Exception:
                sched = None
        if not _in_range(sched, fd, td):
            continue
        status = r.get("status") or ""
        if status in counts:
            counts[status] += 1
        if sched is not None and sched < today and status not in ("Closed", "Cancelled"):
            techs, drivers = _team_people(r["name"])
            people = [techs[m] for m in techs] + [drivers[m] for m in drivers]
            overdue.append(
                {
                    "work_order": r["name"],
                    "status": status,
                    "scheduled_date": str(sched),
                    "days_overdue": (today - sched).days,
                    "customer": r.get("customer") or "",
                    "team": ", ".join(people),
                }
            )
    overdue.sort(key=lambda o: -o["days_overdue"])
    return {
        "counts": counts,
        "total": sum(counts.values()),
        "overdue": overdue,
        "overdue_count": len(overdue),
        "today": str(today),
    }


@frappe.whitelist()
def get_revenue_report(from_date=None, to_date=None):
    """Report 5 — Revenue: invoiced vs collected vs outstanding.

    Invoiced = submitted Sales Invoices (docstatus 1, not a return),
    filtered by posting_date, grouped by customer. Collected = the
    Collections rows, grouped by the parent Work Order's customer and
    filtered by the parent's Scheduled Date. Outstanding = invoiced
    minus collected, per customer and overall. The two sides use
    different dates (invoice posting date vs work-order scheduled
    date) because a collection has no date of its own.
    """
    _require_manager()
    fd = _parse_date(from_date)
    td = _parse_date(to_date)
    inv_rows = frappe.db.sql(
        """
        SELECT customer, SUM(grand_total) AS total, COUNT(*) AS n
        FROM `tabSales Invoice`
        WHERE docstatus = 1 AND is_return = 0
          AND (%s IS NULL OR posting_date >= %s)
          AND (%s IS NULL OR posting_date <= %s)
        GROUP BY customer
        """,
        (fd, fd, td, td),
        as_dict=True,
    )
    invoiced_by_customer = {}
    invoiced_total = 0
    for r in inv_rows:
        customer = r.get("customer") or ""
        invoiced_by_customer[customer] = flt(r.get("total"))
        invoiced_total += flt(r.get("total"))
    coll_rows = frappe.db.sql(
        """
        SELECT wo.customer, wo.scheduled_date, c.amount
        FROM `tabInstallation Work Order Collection` c
        JOIN `tabInstallation Work Order` wo ON wo.name = c.parent
        """,
        as_dict=True,
    )
    collected_by_customer = {}
    collected_total = 0
    for r in coll_rows:
        sched = r.get("scheduled_date")
        if sched is not None:
            try:
                sched = getdate(sched)
            except Exception:
                sched = None
        if not _in_range(sched, fd, td):
            continue
        customer = r.get("customer") or ""
        collected_by_customer[customer] = collected_by_customer.get(customer, 0) + flt(r.get("amount"))
        collected_total += flt(r.get("amount"))
    customers = sorted(set(invoiced_by_customer) | set(collected_by_customer))
    by_customer = []
    for customer in customers:
        inv = invoiced_by_customer.get(customer, 0)
        col = collected_by_customer.get(customer, 0)
        by_customer.append(
            {
                "customer": customer,
                "invoiced": inv,
                "collected": col,
                "outstanding": flt(inv) - flt(col),
            }
        )
    by_customer.sort(key=lambda r: -r["invoiced"])
    return {
        "by_customer": by_customer,
        "totals": {
            "invoiced": invoiced_total,
            "collected": collected_total,
            "outstanding": flt(invoiced_total) - flt(collected_total),
        },
        "currency": _currency(),
    }


def _completion_date(wo_name, execution_date):
    """Best completion date for a finished Work Order.

    Prefers Execution Date when set. Otherwise the earliest date the
    status became Done - Pending Approval, read from the Version log
    (the log stores the status in Arabic display form, so both the
    English and the Arabic value are matched). Returns a date or None
    when neither is available.
    """
    if execution_date:
        try:
            return getdate(execution_date)
        except Exception:
            pass
    versions = frappe.db.sql(
        """
        SELECT creation, data FROM `tabVersion`
        WHERE ref_doctype='Installation Work Order' AND docname=%s
        ORDER BY creation
        """,
        (wo_name,),
        as_dict=True,
    )
    for v in versions:
        try:
            data = json.loads(v.get("data") or "{}")
        except Exception:
            continue
        for change in data.get("changed") or []:
            if len(change) >= 3 and change[0] == "status" and change[2] in ("Done - Pending Approval", DONE_AR):
                try:
                    return getdate(v.get("creation"))
                except Exception:
                    return None
    return None


@frappe.whitelist()
def get_performance_report(from_date=None, to_date=None):
    """Report 6 — Technician performance.

    Per person (technician/driver): completed orders (Done - Pending
    Approval / Closed), on-time rate and average completion time.
    On-time = completed on or before the Scheduled Date. The
    completion date is the Execution Date when set, otherwise the
    earliest date the status became Done - Pending Approval (from the
    Version log). Orders with no completion date and no Scheduled
    Date are excluded from the on-time and average calculations, and
    the report says how many were excluded, because most orders have
    no Execution Date.
    """
    _require_manager()
    fd = _parse_date(from_date)
    td = _parse_date(to_date)
    orders = _finished_orders(fd, td)
    name_cache = {}
    people = {}
    for wo in orders:
        techs, drivers = _team_people(wo["name"])
        persons = [("Technician", m) for m in techs] + [("Driver", m) for m in drivers]
        sched = None
        if wo.get("scheduled_date"):
            try:
                sched = getdate(wo["scheduled_date"])
            except Exception:
                sched = None
        exec_date = frappe.db.get_value("Installation Work Order", wo["name"], "execution_date")
        completed = _completion_date(wo["name"], exec_date)
        on_time = None
        delta_days = None
        if completed is not None and sched is not None:
            on_time = completed <= sched
            delta_days = (completed - sched).days
        for role, member in persons:
            bucket = people.setdefault(
                (member, role),
                {"completed": 0, "on_time": 0, "with_dates": 0, "delta_sum": 0, "delta_n": 0},
            )
            bucket["completed"] += 1
            if on_time is not None:
                bucket["with_dates"] += 1
                if on_time:
                    bucket["on_time"] += 1
                if delta_days is not None:
                    bucket["delta_sum"] += delta_days
                    bucket["delta_n"] += 1
    rows = []
    for (member, role), b in people.items():
        with_dates = b["with_dates"]
        rows.append(
            {
                "member": member,
                "member_name": _member_name(member, name_cache),
                "role": role,
                "completed": b["completed"],
                "on_time_rate": (round(100.0 * b["on_time"] / with_dates, 1) if with_dates else None),
                "on_time_count": b["on_time"],
                "with_dates": with_dates,
                "avg_completion_days": (
                    round(b["delta_sum"] / b["delta_n"], 1) if b["delta_n"] else None
                ),
            }
        )
    rows.sort(key=lambda r: (-r["completed"], r["member_name"] or ""))
    return {"rows": rows, "currency": _currency()}


@frappe.whitelist()
def get_services_report(from_date=None, to_date=None):
    """Report 7 — Additional services.

    Most common additional services on finished orders: how many rows
    (count), their total amounts (sum of line_amount), and the
    approval rate (customer-approved rows / all rows). Date filter is
    on the parent Work Order's Scheduled Date. Only Done - Pending
    Approval / Closed orders.
    """
    _require_manager()
    fd = _parse_date(from_date)
    td = _parse_date(to_date)
    orders = _finished_orders(fd, td)
    order_names = {wo["name"] for wo in orders}
    svc_rows = frappe.db.sql(
        """
        SELECT parent, service_item, source, qty, unit_rate, line_amount, customer_approved
        FROM `tabInstallation Additional Service`
        WHERE parenttype='Installation Work Order'
        """,
        as_dict=True,
    )
    by_service = {}
    for r in svc_rows:
        if r.get("parent") not in order_names:
            continue
        service = r.get("service_item") or ""
        bucket = by_service.setdefault(
            service, {"count": 0, "total_amount": 0, "approved": 0, "qty": 0}
        )
        bucket["count"] += 1
        bucket["total_amount"] += flt(r.get("line_amount"))
        bucket["qty"] += flt(r.get("qty"))
        if r.get("customer_approved"):
            bucket["approved"] += 1
    rows = []
    for service, b in by_service.items():
        rows.append(
            {
                "service_item": service,
                "count": b["count"],
                "qty": b["qty"],
                "total_amount": b["total_amount"],
                "approved": b["approved"],
                "approval_rate": (round(100.0 * b["approved"] / b["count"], 1) if b["count"] else None),
            }
        )
    rows.sort(key=lambda r: (-r["count"], r["service_item"] or ""))
    return {
        "rows": rows,
        "totals": {
            "count": sum(r["count"] for r in rows),
            "total_amount": sum(r["total_amount"] for r in rows),
        },
        "currency": _currency(),
    }


@frappe.whitelist()
def get_work_orders_list(search=None, status=None, team_member=None, from_date=None, to_date=None, limit_start=0, limit=20):
    """Work Order list for the Studio list page (/work-orders).

    One page of Work Orders with the Desk list's columns (ID, Status,
    Customer, Service item, Scheduled Date, Team, Sales Order) plus the
    total count for "Showing X of Y". Filters: free-text search (WO
    number or customer), exact status, team member (any team column),
    Scheduled Date range. 20 rows per page, newest (highest name)
    first — the same order as the Desk list.

    Scoping is the Desk's own: managers see every order;
    technicians/drivers see only the orders they are on the team of
    (get_allowed_work_order_names); anyone else sees nothing. The
    scoping is enforced here, server-side — the page never decides
    visibility itself.

    Date range follows the reports: with a bound, an order with a NULL
    Scheduled Date cannot be placed in the range and is excluded; with
    no bounds, NULL-dated orders are included.

    Also returns the team-member list for the Team filter dropdown
    (id, name, role).
    """
    fd = _parse_date(from_date)
    td = _parse_date(to_date)
    allowed = get_allowed_work_order_names()
    if allowed == []:
        return {"rows": [], "total": 0, "team_members": []}

    conditions = []
    params = {}
    if status and status in ALL_STATUSES:
        conditions.append("status = %(status)s")
        params["status"] = status
    q = (search or "").strip()
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        conditions.append("(name LIKE %(q)s OR customer LIKE %(q)s)")
        params["q"] = like
    if team_member:
        conditions.append(
            """name IN (
                SELECT DISTINCT parent FROM `tabInstallation Work Order Team`
                WHERE parenttype='Installation Work Order' AND parentfield='team'
                  AND (technician=%(tm)s OR driver=%(tm)s OR assistant=%(tm)s)
            )"""
        )
        params["tm"] = team_member
    if allowed is not None:
        conditions.append("name IN %(allowed)s")
        params["allowed"] = list(allowed)

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    rows = frappe.db.sql(
        """
        SELECT name, status, customer, service_item, service_item_name,
               scheduled_date, sales_order
        FROM `tabInstallation Work Order`
        """
        + where
        + """
        ORDER BY name DESC
        """,
        params,
        as_dict=True,
    )
    out = []
    for r in rows:
        sched = r.get("scheduled_date")
        if sched is not None:
            try:
                sched = getdate(sched)
            except Exception:
                sched = None
        if _in_range(sched, fd, td):
            r["scheduled_date"] = str(sched) if sched else None
            out.append(r)
    total = len(out)
    start = max(0, cint(limit_start))
    page_len = cint(limit) or 20
    page = out[start:start + page_len]
    # Team display names for the page's orders, one query.
    team_by_order = {}
    if page:
        team_rows = frappe.db.sql(
            """
            SELECT parent, technician, technician_name, driver, driver_name,
                   assistant, assistant_name
            FROM `tabInstallation Work Order Team`
            WHERE parenttype='Installation Work Order' AND parentfield='team'
              AND parent IN %(names)s ORDER BY parent, idx
            """,
            {"names": [r["name"] for r in page]},
            as_dict=True,
        )
        for tr in team_rows:
            names = team_by_order.setdefault(tr["parent"], [])
            for field, name_field in (
                ("technician", "technician_name"),
                ("driver", "driver_name"),
                ("assistant", "assistant_name"),
            ):
                member = tr.get(field)
                if member:
                    names.append(tr.get(name_field) or member)
    for r in page:
        r["team"] = "، ".join(team_by_order.get(r["name"], []))
        # The list shows the service item NAME (like the Desk list's
        # "اسم صنف الخدمة"); the code is only a fallback.
        r["service_item_display"] = r.get("service_item_name") or r.get("service_item") or ""
    members = frappe.get_all(
        "Installation Team Member",
        fields=["name", "member_name", "role"],
        order_by="role, member_name",
    )
    return {
        "rows": page,
        "total": total,
        "team_members": [
            {"id": m.name, "name": m.member_name, "role": m.role} for m in members
        ],
    }
