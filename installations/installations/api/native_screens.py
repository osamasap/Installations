"""Native Desk screen APIs for the clean Installations app.

Identity is the ERPNext Employee and assignment eligibility follows the
designation mapping on the Company Installations tab. No endpoint creates
accounts or master data.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

from installations.installations.setup import config

MANAGER_ROLES = frozenset(("System Manager", "Installation Manager"))
ALL_STATUSES = (
    "Open",
    "Assigned",
    "In Progress",
    "Done - Pending Approval",
    "Closed",
    "Cancelled",
)
SLOT_FIELDS = (
    ("technician", "Technician"),
    ("driver", "Driver"),
    ("assistant", "Assistant"),
)
FINANCE_ROLES = frozenset(("Accounts User", "Accounts Manager"))
COLLECTIONS_ACCOUNT_FIELD = "custom_default_technicians_collections_account"


def employee_label(employee_name, employee_code=None):
    """Display label for team members: employee name only, never the code."""
    return (employee_name or "").strip() or (employee_code or "").strip()


def _roles(user=None):
    return set(frappe.get_roles(user or frappe.session.user))


def _is_manager(user=None):
    user = user or frappe.session.user
    return user == "Administrator" or bool(_roles(user) & MANAGER_ROLES)


def _is_pure_technician(user=None):
    user = user or frappe.session.user
    roles = _roles(user)
    return (
        user != "Administrator"
        and "Installation Technician" in roles
        and not roles & MANAGER_ROLES
    )


def _my_employee(user=None):
    user = user or frappe.session.user
    rows = frappe.get_all(
        "Employee",
        filters={"user_id": user},
        fields=["name", "employee_name", "designation", "company", "status"],
        order_by="name asc",
    )
    if len(rows) > 1:
        frappe.throw(
            _("More than one employee is linked to this user. Ask an administrator to fix the link.")
        )
    return rows[0] if rows else None


def _employee_map(employee_ids):
    ids = sorted({value for value in employee_ids or [] if value})
    if not ids:
        return {}
    return {
        row.name: row
        for row in frappe.get_all(
            "Employee",
            filters={"name": ["in", ids]},
            fields=["name", "employee_name", "designation", "company", "status", "user_id"],
        )
    }


def _team_rows(work_order_names=None):
    filters = {"parenttype": "Installation Work Order", "parentfield": "team"}
    if work_order_names is not None:
        if not work_order_names:
            return []
        filters["parent"] = ["in", list(work_order_names)]
    fields = ["parent", "idx", "notes"]
    for field, _role in SLOT_FIELDS:
        fields.extend([field, field + "_name"])
    return frappe.get_all(
        "Installation Work Order Team",
        filters=filters,
        fields=fields,
        order_by="parent asc, idx asc",
    )


def assignments_for_orders(work_order_names):
    """Return {work_order: [{employee, employee_name, role, designation}]}."""
    rows = _team_rows(work_order_names)
    employee_ids = [
        row.get(field)
        for row in rows
        for field, _role in SLOT_FIELDS
        if row.get(field)
    ]
    employees = _employee_map(employee_ids)
    result = {name: [] for name in work_order_names or []}
    seen = {name: set() for name in result}
    for row in rows:
        parent = row.parent
        result.setdefault(parent, [])
        seen.setdefault(parent, set())
        for field, role in SLOT_FIELDS:
            employee_id = row.get(field)
            if not employee_id:
                continue
            key = (employee_id, role)
            if key in seen[parent]:
                continue
            seen[parent].add(key)
            employee = employees.get(employee_id)
            result[parent].append(
                {
                    "employee": employee_id,
                    "employee_name": (
                        employee.employee_name
                        if employee
                        else row.get(field + "_name") or employee_id
                    ),
                    "employee_label": employee_label(
                        employee.employee_name
                        if employee
                        else row.get(field + "_name") or employee_id,
                        employee_id,
                    ),
                    "role": role,
                    "designation": employee.designation if employee else "",
                }
            )
    return result


def _allowed_work_order_names(user=None):
    """None for managers; Accounts by Company scope; field staff assigned."""
    user = user or frappe.session.user
    if _is_manager(user):
        return None
    if _roles(user) & FINANCE_ROLES:
        companies = frappe.get_list("Company", pluck="name", user=user)
        if not companies:
            return []
        return frappe.get_all(
            "Installation Work Order",
            filters={"company": ["in", companies]},
            pluck="name",
        )
    if not _is_pure_technician(user):
        return []
    employee = _my_employee(user)
    if not employee:
        return []
    return frappe.db.sql(
        """
        SELECT DISTINCT parent
        FROM `tabInstallation Work Order Team`
        WHERE parenttype='Installation Work Order' AND parentfield='team'
          AND (technician=%(employee)s OR driver=%(employee)s
               OR assistant=%(employee)s)
        """,
        {"employee": employee.name},
        pluck=True,
    )


def _parse_date(value):
    if not value:
        return None
    try:
        return getdate(value)
    except Exception:
        frappe.throw(_("Enter a valid date."))


def _in_range(value, from_date, to_date):
    if from_date is None and to_date is None:
        return True
    if value is None:
        return False
    return not ((from_date and value < from_date) or (to_date and value > to_date))


def _company_currency(company=None):
    company = company or frappe.db.get_default("company")
    if company:
        currency = frappe.db.get_value("Company", company, "default_currency")
        if currency:
            return currency
    return frappe.db.get_default("currency")


def _custody_payload():
    if not _is_pure_technician():
        return None
    employee = _my_employee()
    if not employee:
        return {"setup_required": True, "reason": "employee", "balance": None}
    company = employee.company or frappe.db.get_default("company")
    if employee.designation not in config.collector_designations(company):
        return None
    if not company or not frappe.db.has_column("Company", COLLECTIONS_ACCOUNT_FIELD):
        return {"setup_required": True, "reason": "account", "balance": None}
    account = frappe.db.get_value("Company", company, COLLECTIONS_ACCOUNT_FIELD)
    if not account:
        return {"setup_required": True, "reason": "account", "balance": None}
    balance = frappe.db.sql(
        """
        SELECT COALESCE(SUM(debit - credit), 0)
        FROM `tabGL Entry`
        WHERE account=%s AND party_type='Employee' AND party=%s AND docstatus=1
        """,
        (account, employee.name),
    )[0][0]
    return {
        "setup_required": False,
        "balance": flt(balance),
        "currency": _company_currency(company),
        "employee": employee.name,
        "employee_name": employee.employee_name,
    }


@frappe.whitelist()
def get_native_context():
    employee = _my_employee() if frappe.session.user != "Administrator" else None
    return {
        "user": frappe.session.user,
        "is_manager": _is_manager(),
        "is_pure_technician": _is_pure_technician(),
        "is_accounts": bool(_roles() & FINANCE_ROLES),
        "can_create_work_order": bool(
            _is_manager() and frappe.has_permission("Installation Work Order", "create")
        ),
        "employee": employee,
        "setup_required": bool(_is_pure_technician() and not employee),
        "custody": _custody_payload(),
        "map_default_center": config.map_default_center(),
        "map_default_bounds": config.map_default_bounds(),
    }


def _parse_names(names):
    """Exact Work Order names filter (comma list or JSON list).

    None means no filter; an empty list means filter to nothing.
    Role/assignment scoping still applies on top of it.
    """
    if names is None:
        return None
    if isinstance(names, (list, tuple)):
        return [str(name) for name in names if name]
    text = str(names).strip()
    if not text:
        return None
    if text.startswith("["):
        try:
            parsed = json.loads(text)
        except Exception:
            return []
        if isinstance(parsed, list):
            return [str(name) for name in parsed if name]
        return []
    return [part.strip() for part in text.split(",") if part.strip()]


@frappe.whitelist()
def get_work_orders_list(
    search=None,
    status=None,
    employee=None,
    from_date=None,
    to_date=None,
    names=None,
    limit_start=0,
    limit=20,
):
    """Native Work Orders list, scoped server-side by role/assignment."""
    from_date = _parse_date(from_date)
    to_date = _parse_date(to_date)
    if from_date and to_date and from_date > to_date:
        frappe.throw(_("From date must be before or equal to To date."))
    allowed = _allowed_work_order_names()
    if allowed == []:
        return {
            "rows": [],
            "total": 0,
            "employees": _employee_filter_options(),
            "context": get_native_context(),
        }

    conditions = []
    params = {}
    if status:
        if status not in ALL_STATUSES:
            frappe.throw(_("Unknown work order status."))
        conditions.append("status=%(status)s")
        params["status"] = status
    query = (search or "").strip()
    if query:
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        conditions.append("(name LIKE %(query)s OR customer LIKE %(query)s)")
        params["query"] = "%" + escaped + "%"
    if allowed is not None:
        conditions.append("name IN %(allowed)s")
        params["allowed"] = tuple(allowed)
    wanted = _parse_names(names)
    if wanted is not None:
        if not wanted:
            conditions.append("1 = 0")
        else:
            conditions.append("name IN %(wanted)s")
            params["wanted"] = tuple(wanted)
    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    rows = frappe.db.sql(
        """
        SELECT name, status, customer, service_item, service_item_name,
               scheduled_date, installation_job_type, location,
               location_link, company
        FROM `tabInstallation Work Order`
        {}
        ORDER BY name DESC
        """.format(where),
        params,
        as_dict=True,
    )

    filtered = []
    for row in rows:
        scheduled = getdate(row.scheduled_date) if row.scheduled_date else None
        if _in_range(scheduled, from_date, to_date):
            row.scheduled_date = str(scheduled) if scheduled else None
            filtered.append(row)

    if employee:
        assignments = assignments_for_orders([row.name for row in filtered])
        filtered = [
            row
            for row in filtered
            if any(
person.get("employee") == employee
                for person in assignments.get(row.name, [])
            )
        ]

    total = len(filtered)
    start = max(0, cint(limit_start))
    page_length = min(max(cint(limit) or 20, 1), 100)
    page = filtered[start : start + page_length]
    assignments = assignments_for_orders([row.name for row in page])
    for row in page:
        people = assignments.get(row.name, [])
        if _is_pure_technician():
            for person in people:
                person["employee_label"] = person.get("employee_name") or ""
        row.team = ", ".join(person["employee_label"] for person in people)
        row.team_people = people
        row.service_item_display = row.service_item_name or row.service_item or ""
        coordinates = _coordinates(row.pop("location", None))
        location_link = (row.pop("location_link", None) or "").strip()
        row.has_location = bool(coordinates or location_link)
        if coordinates:
            # Pin opens navigation/directions directly (one click),
            # same as the pin inside the work order.
            row.location_url = (
                "https://www.google.com/maps/dir/?api=1&destination="
                f"{coordinates['lat']},{coordinates['lng']}&travelmode=driving&dir_action=navigate"
            )
        elif location_link.startswith(("http://", "https://")):
            row.location_url = location_link
        else:
            row.location_url = None
    return {
        "rows": page,
        "total": total,
        "employees": _employee_filter_options(),
        "context": get_native_context(),
    }


def _employee_filter_options():
    """Active team employees: mapped designations across companies.

    Pure technicians/drivers get no employee directory at all: their
    list is already scoped to their own assigned Work Orders.
    """
    if _is_pure_technician():
        return []
    designations = sorted(config.all_mapped_designations())
    if not designations:
        return []
    rows = frappe.get_all(
        "Employee",
        filters={
            "status": "Active",
            "designation": ["in", designations],
        },
        fields=["name", "employee_name", "designation", "company"],
        order_by="employee_name asc, name asc",
    )
    role_by_company_designation = {}
    mapping_fields = config.DESIGNATION_MAPPING_FIELDS
    if all(frappe.db.has_column("Company", field) for field in mapping_fields.values()):
        for company in frappe.get_all(
            "Company", fields=["name"] + list(mapping_fields.values())
        ):
            for slot, field in mapping_fields.items():
                designation = company.get(field)
                if designation:
                    role_by_company_designation.setdefault(
                        (company.name, designation), []
                    ).append(slot.title())
    for row in rows:
        row.employee_label = employee_label(row.employee_name, row.name)
        row.roles = role_by_company_designation.get(
            (row.company, row.designation), []
        )
        row.role = row.roles[0] if row.roles else ""
    return rows


@frappe.whitelist(methods=["POST"])
def mark_notification_read(name):
    from installations.installations.api.technician_notifications import (
        mark_notification_read as _mark_notification_read,
    )

    return _mark_notification_read(name)


@frappe.whitelist(methods=["POST"])
def mark_all_notifications_read():
    from installations.installations.api.technician_notifications import (
        mark_all_notifications_read as _mark_all_notifications_read,
    )

    return _mark_all_notifications_read()


@frappe.whitelist()
def search_assignment_candidates(doctype, txt, searchfield, start, page_len, filters):
    """Link-field search for Employee assignment pickers.

    The slot determines the mapped designation server-side, so no designation
    name is baked into Desk JavaScript.  Already-selected employees are
    excluded by the client-supplied list, while the current cell is retained
    by the client before it calls this method.
    """
    if not _is_manager():
        frappe.throw(_("Only an installation manager can assign employees."), frappe.PermissionError)
    if isinstance(filters, str):
        filters = json.loads(filters or "{}")
    filters = filters or {}
    slot = (filters.get("slot") or "").strip().lower()
    slot_labels = {
        "technician": "Technician Designation",
        "driver": "Driver Designation",
        "assistant": "Assistant Designation",
    }
    if slot not in slot_labels:
        frappe.throw(_("Unknown installation assignment slot."))
    company = filters.get("company") or frappe.db.get_default("company")
    if not company or not frappe.db.exists("Company", company):
        frappe.throw(_("A valid company is required for assignment candidates."))
    designation = config.mapped_designation(company, slot)
    if not designation:
        frappe.throw(
            _(
                "Choose the {0} on the Company Installations "
                "tab before assigning employees."
            ).format(_(slot_labels[slot]))
        )
    excluded = filters.get("exclude") or []
    if isinstance(excluded, str):
        excluded = json.loads(excluded)
    conditions = [
        "status='Active'",
        "company=%(company)s",
        "designation=%(designation)s",
        "(name LIKE %(txt)s OR employee_name LIKE %(txt)s)",
    ]
    params = {
        "company": company,
        "designation": designation,
        "txt": "%" + (txt or "") + "%",
        "start": cint(start),
        "page_len": cint(page_len) or 20,
    }
    if excluded:
        conditions.append("name NOT IN %(exclude)s")
        params["exclude"] = tuple(excluded)
    return frappe.db.sql(
        """
        SELECT name, CONCAT(employee_name, ' (', name, ')')
        FROM `tabEmployee`
        WHERE {}
        ORDER BY employee_name ASC, name ASC
        LIMIT %(start)s, %(page_len)s
        """.format(" AND ".join(conditions)),
        params,
    )


@frappe.whitelist()
def get_work_order_native_context(work_order):
    """Role, custody and assignment data for the native detail form."""
    doc = frappe.get_doc("Installation Work Order", work_order)
    doc.check_permission("read")
    assignments = assignments_for_orders([doc.name]).get(doc.name, [])
    if _is_pure_technician():
        for person in assignments:
            person["employee_label"] = person.get("employee_name") or ""
    return {
        "context": get_native_context(),
        "assignments": assignments,
        "company": doc.get("company") or frappe.db.get_default("company"),
    }


def _require_schedule_manager():
    if not _is_manager():
        frappe.throw(
            _("Only an installation manager can view the schedule."),
            frappe.PermissionError,
        )


def _time_label(value, default):
    if not value:
        return default
    if hasattr(value, "strftime"):
        return value.strftime("%H:%M")
    if hasattr(value, "total_seconds"):
        seconds = int(value.total_seconds())
        return "{:02d}:{:02d}".format(seconds // 3600, (seconds % 3600) // 60)
    return str(value)[:5]


def _coordinates(value):
    if not value:
        return None
    try:
        data = json.loads(value) if isinstance(value, str) else value
        feature = (data.get("features") or [None])[0]
        coords = feature["geometry"]["coordinates"]
        lng, lat = float(coords[0]), float(coords[1])
    except Exception:
        return None
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return None
    return {"lat": lat, "lng": lng}


def _installation_counts(rows):
    """Batch version of visit_summary.installation_count_for for schedule pins."""
    names = [row.name for row in rows]
    if not names:
        return {}
    bundle_items = {}
    for row in frappe.get_all(
        "Installation Bundle Component",
        filters={"parenttype": "Installation Work Order", "parent": ["in", names]},
        fields=["parent", "bundle_item"],
    ):
        if row.bundle_item:
            bundle_items.setdefault(row.parent, set()).add(row.bundle_item)
    sales_items = {}
    for row in frappe.get_all(
        "Installation Sales Item",
        filters={"parenttype": "Installation Work Order", "parent": ["in", names]},
        fields=["parent", "item_code", "qty"],
    ):
        sales_items.setdefault(row.parent, []).append(row)
    counts = {}
    for row in rows:
        count = row.get("installation_count_override")
        if not count:
            lines = sales_items.get(row.name, [])
            bundles = bundle_items.get(row.name, set())
            count = sum(flt(line.qty) for line in lines if line.item_code in bundles)
            if not count and row.get("service_item"):
                count = sum(
                    flt(line.qty)
                    for line in lines
                    if line.item_code == row.service_item
                )
            if not count and row.get("installation_job_type") == "External Installation":
                count = 1
        counts[row.name] = count or 0
    return counts


@frappe.whitelist()
def get_schedule(from_date=None, to_date=None, search=None, status=None, employee=None, include_cancelled=0):
    """Native schedule data for Map/Calendar/Grid/Timeline/Gantt.

    Manager/supervisor only. Resources are active Employees whose
    designation is mapped to a team slot on a Company Installations tab.
    """
    _require_schedule_manager()
    from_date = _parse_date(from_date) or getdate()
    to_date = _parse_date(to_date) or from_date
    if from_date > to_date:
        frappe.throw(_("From date must be before or equal to To date."))
    if status and status not in ALL_STATUSES and status != "active":
        frappe.throw(_("Unknown work order status."))

    rows = frappe.get_all(
        "Installation Work Order",
        filters={
            **({} if cint(include_cancelled) else {"status": ["!=", "Cancelled"]}),
            "scheduled_date": ["between", [from_date, to_date]],
        },
        fields=[
            "name", "customer", "customer_address", "customer_phone",
            "service_item", "service_item_name", "installation_job_type",
            "notes", "status", "scheduled_date", "scheduled_start_time",
            "scheduled_end_time", "location", "creation", "sales_order",
            "installation_count_override", "company",
        ],
        order_by="scheduled_date asc, scheduled_start_time asc, name asc",
    )
    events = []
    for row in rows:
        day = getdate(row.scheduled_date)
        if not (from_date <= day <= to_date):
            continue
        if status == "active" and row.status in ("Closed", "Cancelled"):
            continue
        if status and status != "active" and row.status != status:
            continue
        row.scheduled_date = str(day)
        row.scheduled_start_time = _time_label(row.scheduled_start_time, "09:00")
        row.scheduled_end_time = _time_label(row.scheduled_end_time, "10:00")
        row.coordinates = _coordinates(row.location)
        row.pop("location", None)
        events.append(row)

    installation_counts = _installation_counts(events)
    for row in events:
        row.installation_count = installation_counts.get(row.name, 0)
        row.pop("installation_count_override", None)
    assignments = assignments_for_orders([row.name for row in events])
    query = (search or "").strip().lower()
    filtered = []
    for row in events:
        team = assignments.get(row.name, [])
        row.team = team
        if employee and not any(person.get("employee") == employee for person in team):
            continue
        if query:
            haystack = " ".join(
                str(value or "")
                for value in (
                    row.name, row.customer, row.customer_address,
                    row.service_item_name, row.service_item, row.sales_order,
                    " ".join(person["employee_name"] for person in team),
                )
            ).lower()
            if query not in haystack:
                continue
        filtered.append(row)

    resources = _employee_filter_options()
    return {
        "events": filtered,
        "resources": resources,
        "unlocated": [row.name for row in filtered if not row.coordinates],
        "from_date": str(from_date),
        "to_date": str(to_date),
        "can_reschedule": _is_manager(),
        "map_default_center": config.map_default_center(),
        "map_default_bounds": config.map_default_bounds(),
        "context": get_native_context(),
    }


@frappe.whitelist(methods=["POST"])
def reschedule_work_order(work_order, scheduled_date, start_time, end_time, allow_conflict=0):
    """Manager-only drag reschedule with Employee conflict detection."""
    _require_schedule_manager()
    doc = frappe.get_doc("Installation Work Order", work_order)
    doc.check_permission("write")
    day = _parse_date(scheduled_date)
    if not day:
        frappe.throw(_("Enter a valid date."))
    start = _time_label(start_time, None)
    end = _time_label(end_time, None)
    if not start or not end or end <= start:
        frappe.throw(_("End must be after Start."))

    my_people = assignments_for_orders([doc.name]).get(doc.name, [])
    my_ids = {person.get("employee") for person in my_people}
    conflicts = []
    if my_ids:
        others = frappe.get_all(
            "Installation Work Order",
            filters={
                "name": ["!=", doc.name],
                "status": ["!=", "Cancelled"],
                "scheduled_date": day,
            },
            fields=["name", "scheduled_start_time", "scheduled_end_time"],
        )
        other_assignments = assignments_for_orders([row.name for row in others])
        for row in others:
            other_start = _time_label(row.scheduled_start_time, "09:00")
            other_end = _time_label(row.scheduled_end_time, "10:00")
            if other_end <= start or end <= other_start:
                continue
            clash = [
                person
                for person in other_assignments.get(row.name, [])
                if person.get("employee") in my_ids
            ]
            if clash:
                conflicts.append(
                    {
                        "work_order": row.name,
                        "scheduled_date": str(day),
                        "start_time": other_start,
                        "end_time": other_end,
                        "members": clash,
                    }
                )
    if conflicts and not cint(allow_conflict):
        return {"ok": False, "conflicts": conflicts}
    doc.scheduled_date = day
    doc.scheduled_start_time = start + ":00"
    doc.scheduled_end_time = end + ":00"
    doc.save()
    return {"ok": True, "conflicts": conflicts}


DONE_STATUSES = ("Done - Pending Approval", "Closed")


def _require_report_manager():
    if not _is_manager():
        frappe.throw(
            _("Only installation managers can view these reports."),
            frappe.PermissionError,
        )


def _report_dates(from_date, to_date):
    from_date = _parse_date(from_date)
    to_date = _parse_date(to_date)
    if from_date and to_date and from_date > to_date:
        frappe.throw(_("From date must be before or equal to To date."))
    return from_date, to_date


def _finished_orders(from_date, to_date):
    rows = frappe.get_all(
        "Installation Work Order",
        filters={"status": ["in", list(DONE_STATUSES)]},
        fields=[
            "name", "status", "scheduled_date", "installation_job_type",
            "customer", "sales_order", "service_item", "execution_date",
        ],
        order_by="scheduled_date asc, name asc",
    )
    result = []
    for row in rows:
        scheduled = getdate(row.scheduled_date) if row.scheduled_date else None
        if _in_range(scheduled, from_date, to_date):
            row.scheduled_date = str(scheduled) if scheduled else None
            result.append(row)
    return result


def _person_key(person):
    return person.get("employee")


def _pivot(people_counts, columns, people_meta):
    rows = []
    totals = {column: 0 for column in columns}
    grand = 0
    for (person_id, role), counts in people_counts.items():
        total = sum(counts.get(column, 0) for column in columns)
        meta = people_meta.get(person_id, {})
        rows.append(
            {
                "employee": meta.get("employee"),
                "member_name": meta.get("employee_name") or person_id,
                "employee_name": meta.get("employee_name") or person_id,
                "employee_label": employee_label(meta.get("employee_name") or person_id, person_id),
                "role": role,
                "designation": meta.get("designation"),
                "counts": {column: counts.get(column, 0) for column in columns},
                "total": total,
                "commission": 0,
            }
        )
        for column in columns:
            totals[column] += counts.get(column, 0)
        grand += total
    rows.sort(key=lambda row: (-row["total"], row["employee_name"] or ""))
    totals["total"] = grand
    totals["commission"] = 0
    return {"columns": columns, "rows": rows, "totals": totals, "currency": _company_currency()}


def _bundle_types(work_order):
    return frappe.get_all(
        "Installation Bundle Component",
        filters={"parent": work_order, "parenttype": "Installation Work Order"},
        pluck="bundle_item",
        distinct=True,
    )


@frappe.whitelist()
def get_reports_hub():
    _require_report_manager()
    orders = _finished_orders(None, None)
    assignments = assignments_for_orders([row.name for row in orders])
    totals = {}
    meta = {}
    for order in orders:
        types = [value for value in _bundle_types(order.name) if value]
        if not types:
            continue
        people = {}
        for person in assignments.get(order.name, []):
            people[_person_key(person)] = person
        for bundle_type in types:
            for person_id, person in people.items():
                totals[person_id] = totals.get(person_id, 0) + 1
                meta[person_id] = person
    rows = [
        {
            "employee": meta[person_id].get("employee"),
            "member_name": meta[person_id]["employee_name"],
            "employee_name": meta[person_id]["employee_name"],
            "employee_label": employee_label(meta[person_id]["employee_name"], person_id),
            "role": meta[person_id]["role"],
            "designation": meta[person_id].get("designation"),
            "total": total,
        }
        for person_id, total in totals.items()
    ]
    rows.sort(key=lambda row: (-row["total"], row["employee_name"] or ""))
    return {"rows": rows, "total": sum(totals.values()), "currency": _company_currency()}


@frappe.whitelist()
def get_bundles_report(from_date=None, to_date=None):
    _require_report_manager()
    from_date, to_date = _report_dates(from_date, to_date)
    orders = _finished_orders(from_date, to_date)
    assignments = assignments_for_orders([row.name for row in orders])
    people = {}
    meta = {}
    columns = set()
    for order in orders:
        types = [value for value in _bundle_types(order.name) if value]
        persons = [p for p in assignments.get(order.name, []) if p["role"] in ("Technician", "Driver")]
        for bundle_type in types:
            columns.add(bundle_type)
            for person in persons:
                person_id = _person_key(person)
                meta[person_id] = person
                bucket = people.setdefault((person_id, person["role"]), {})
                bucket[bundle_type] = bucket.get(bundle_type, 0) + 1
    return _pivot(people, sorted(columns), meta)


@frappe.whitelist()
def get_maintenance_report(from_date=None, to_date=None):
    _require_report_manager()
    from_date, to_date = _report_dates(from_date, to_date)
    orders = _finished_orders(from_date, to_date)
    assignments = assignments_for_orders([row.name for row in orders])
    people = {}
    meta = {}
    columns = set()
    for order in orders:
        pairs = set()
        if order.installation_job_type == "External Maintenance" and order.service_item:
            pairs.add(order.service_item)
        pairs.update(
            value
            for value in frappe.get_all(
                "Installation Additional Service",
                filters={"parent": order.name, "parenttype": "Installation Work Order"},
                pluck="service_item",
                distinct=True,
            )
            if value
        )
        persons = [p for p in assignments.get(order.name, []) if p["role"] in ("Technician", "Driver")]
        for service in pairs:
            columns.add(service)
            for person in persons:
                person_id = _person_key(person)
                meta[person_id] = person
                bucket = people.setdefault((person_id, person["role"]), {})
                bucket[service] = bucket.get(service, 0) + 1
    return _pivot(people, sorted(columns), meta)


@frappe.whitelist()
def get_collections_report(from_date=None, to_date=None):
    _require_report_manager()
    from_date, to_date = _report_dates(from_date, to_date)
    orders = _finished_orders(from_date, to_date)
    order_names = {row.name for row in orders}
    assignments = assignments_for_orders(list(order_names))
    from installations.installations.api.visit_summary import visit_summary

    amount_to_collect = 0
    for order in orders:
        try:
            due = visit_summary(frappe.get_doc("Installation Work Order", order.name)).get("amount_to_collect")
        except Exception:
            due = None
        if due is not None:
            amount_to_collect += flt(due)

    rows = frappe.get_all(
        "Installation Work Order Collection",
        filters={"parent": ["in", list(order_names)]} if order_names else {"parent": ["=", ""]},
        fields=["parent", "collector", "amount", "mode_of_payment"],
    )
    employees = _employee_map([row.collector for row in rows])
    modes = set()
    people = {}
    meta = {}
    total_by_mode = {}
    total_received = 0
    for row in rows:
        person_id = row.collector
        if not person_id:
            continue
        assigned = next(
            (
                person
                for person in assignments.get(row.parent, [])
                if person.get("employee") == person_id
            ),
            None,
        )
        employee = employees.get(person_id)
        role = assigned["role"] if assigned else ""
        meta[person_id] = {
            "employee": person_id,
            "employee_name": employee.employee_name if employee else person_id,
            "designation": employee.designation if employee else (assigned or {}).get("designation"),
        }
        amount = flt(row.amount)
        mode = row.mode_of_payment or ""
        modes.add(mode)
        bucket = people.setdefault((person_id, role), {"by_mode": {}, "total": 0})
        bucket["by_mode"][mode] = bucket["by_mode"].get(mode, 0) + amount
        bucket["total"] += amount
        total_by_mode[mode] = total_by_mode.get(mode, 0) + amount
        total_received += amount
    result_rows = []
    for (person_id, role), bucket in people.items():
        result_rows.append(
            {
                "employee": meta[person_id].get("employee"),
                "member_name": meta[person_id]["employee_name"],
                "employee_name": meta[person_id]["employee_name"],
            "employee_label": employee_label(meta[person_id]["employee_name"], person_id),
                "role": role,
                "designation": meta[person_id].get("designation"),
                "by_mode": {mode: bucket["by_mode"].get(mode, 0) for mode in sorted(modes)},
                "total": bucket["total"],
            }
        )
    result_rows.sort(key=lambda row: (-row["total"], row["employee_name"] or ""))
    return {
        "modes": sorted(modes),
        "rows": result_rows,
        "totals": {
            "by_mode": {mode: total_by_mode.get(mode, 0) for mode in sorted(modes)},
            "total": total_received,
        },
        "summary": {"amount_to_collect": amount_to_collect, "amount_received": total_received},
        "currency": _company_currency(),
        "orders_in_range": len(order_names),
    }


@frappe.whitelist()
def get_status_report(from_date=None, to_date=None):
    _require_report_manager()
    from_date, to_date = _report_dates(from_date, to_date)
    rows = frappe.get_all(
        "Installation Work Order",
        fields=["name", "status", "scheduled_date", "customer"],
        order_by="scheduled_date asc, name asc",
    )
    counts = {status: 0 for status in ALL_STATUSES}
    overdue_rows = []
    today = getdate()
    for row in rows:
        scheduled = getdate(row.scheduled_date) if row.scheduled_date else None
        if not _in_range(scheduled, from_date, to_date):
            continue
        if row.status in counts:
            counts[row.status] += 1
        if scheduled and scheduled < today and row.status not in ("Closed", "Cancelled"):
            overdue_rows.append((row, scheduled))
    assignments = assignments_for_orders([row.name for row, _scheduled in overdue_rows])
    overdue = [
        {
            "work_order": row.name,
            "status": row.status,
            "scheduled_date": str(scheduled),
            "days_overdue": (today - scheduled).days,
            "customer": row.customer or "",
            "team": ", ".join(p["employee_label"] for p in assignments.get(row.name, [])),
        }
        for row, scheduled in overdue_rows
    ]
    overdue.sort(key=lambda row: -row["days_overdue"])
    return {
        "counts": counts,
        "total": sum(counts.values()),
        "overdue": overdue,
        "overdue_count": len(overdue),
        "today": str(today),
    }


@frappe.whitelist()
def get_revenue_report(from_date=None, to_date=None):
    _require_report_manager()
    from_date, to_date = _report_dates(from_date, to_date)
    invoice_rows = frappe.db.sql(
        """
        SELECT customer, SUM(grand_total) AS total
        FROM `tabSales Invoice`
        WHERE docstatus=1 AND is_return=0
          AND (%s IS NULL OR posting_date >= %s)
          AND (%s IS NULL OR posting_date <= %s)
        GROUP BY customer
        """,
        (from_date, from_date, to_date, to_date),
        as_dict=True,
    )
    invoiced = {row.customer or "": flt(row.total) for row in invoice_rows}
    collection_rows = frappe.db.sql(
        """
        SELECT wo.customer, wo.scheduled_date, c.amount
        FROM `tabInstallation Work Order Collection` c
        JOIN `tabInstallation Work Order` wo ON wo.name=c.parent
        """,
        as_dict=True,
    )
    collected = {}
    for row in collection_rows:
        scheduled = getdate(row.scheduled_date) if row.scheduled_date else None
        if _in_range(scheduled, from_date, to_date):
            collected[row.customer or ""] = collected.get(row.customer or "", 0) + flt(row.amount)
    customers = sorted(set(invoiced) | set(collected))
    by_customer = [
        {
            "customer": customer,
            "invoiced": invoiced.get(customer, 0),
            "collected": collected.get(customer, 0),
            "outstanding": invoiced.get(customer, 0) - collected.get(customer, 0),
        }
        for customer in customers
    ]
    by_customer.sort(key=lambda row: -row["invoiced"])
    invoiced_total = sum(invoiced.values())
    collected_total = sum(collected.values())
    return {
        "by_customer": by_customer,
        "totals": {
            "invoiced": invoiced_total,
            "collected": collected_total,
            "outstanding": invoiced_total - collected_total,
        },
        "currency": _company_currency(),
    }


def _completion_date(order):
    if order.execution_date:
        return getdate(order.execution_date)
    versions = frappe.get_all(
        "Version",
        filters={"ref_doctype": "Installation Work Order", "docname": order.name},
        fields=["creation", "data"],
        order_by="creation asc",
    )
    for version in versions:
        try:
            data = json.loads(version.data or "{}")
        except Exception:
            continue
        for change in data.get("changed") or []:
            if len(change) >= 3 and change[0] == "status" and change[2] == "Done - Pending Approval":
                return getdate(version.creation)
    return None


@frappe.whitelist()
def get_performance_report(from_date=None, to_date=None):
    _require_report_manager()
    from_date, to_date = _report_dates(from_date, to_date)
    orders = _finished_orders(from_date, to_date)
    assignments = assignments_for_orders([row.name for row in orders])
    people = {}
    meta = {}
    for order in orders:
        scheduled = getdate(order.scheduled_date) if order.scheduled_date else None
        completed = _completion_date(order)
        on_time = completed <= scheduled if completed and scheduled else None
        delta = (completed - scheduled).days if completed and scheduled else None
        for person in assignments.get(order.name, []):
            if person["role"] not in ("Technician", "Driver"):
                continue
            person_id = _person_key(person)
            meta[person_id] = person
            bucket = people.setdefault(
                (person_id, person["role"]),
                {"completed": 0, "on_time": 0, "with_dates": 0, "delta_sum": 0, "delta_n": 0},
            )
            bucket["completed"] += 1
            if on_time is not None:
                bucket["with_dates"] += 1
                bucket["on_time"] += 1 if on_time else 0
                bucket["delta_sum"] += delta
                bucket["delta_n"] += 1
    rows = []
    for (person_id, role), bucket in people.items():
        rows.append(
            {
                "employee": meta[person_id].get("employee"),
                "member_name": meta[person_id]["employee_name"],
                "employee_name": meta[person_id]["employee_name"],
            "employee_label": employee_label(meta[person_id]["employee_name"], person_id),
                "role": role,
                "designation": meta[person_id].get("designation"),
                "completed": bucket["completed"],
                "on_time_rate": round(100.0 * bucket["on_time"] / bucket["with_dates"], 1) if bucket["with_dates"] else None,
                "on_time_count": bucket["on_time"],
                "with_dates": bucket["with_dates"],
                "avg_completion_days": round(bucket["delta_sum"] / bucket["delta_n"], 1) if bucket["delta_n"] else None,
            }
        )
    rows.sort(key=lambda row: (-row["completed"], row["employee_name"] or ""))
    return {"rows": rows, "currency": _company_currency()}


@frappe.whitelist()
def get_services_report(from_date=None, to_date=None):
    _require_report_manager()
    from_date, to_date = _report_dates(from_date, to_date)
    orders = _finished_orders(from_date, to_date)
    order_names = {row.name for row in orders}
    rows = frappe.get_all(
        "Installation Additional Service",
        filters={"parent": ["in", list(order_names)]} if order_names else {"parent": ["=", ""]},
        fields=["parent", "service_item", "qty", "line_amount", "customer_approved"],
    )
    by_service = {}
    for row in rows:
        service = row.service_item or ""
        bucket = by_service.setdefault(service, {"count": 0, "total_amount": 0, "approved": 0, "qty": 0})
        bucket["count"] += 1
        bucket["total_amount"] += flt(row.line_amount)
        bucket["qty"] += flt(row.qty)
        bucket["approved"] += 1 if row.customer_approved else 0
    result = [
        {
            "service_item": service,
            "count": bucket["count"],
            "qty": bucket["qty"],
            "total_amount": bucket["total_amount"],
            "approved": bucket["approved"],
            "approval_rate": round(100.0 * bucket["approved"] / bucket["count"], 1) if bucket["count"] else None,
        }
        for service, bucket in by_service.items()
    ]
    result.sort(key=lambda row: (-row["count"], row["service_item"] or ""))
    return {
        "rows": result,
        "totals": {
            "count": sum(row["count"] for row in result),
            "total_amount": sum(row["total_amount"] for row in result),
        },
        "currency": _company_currency(),
    }


@frappe.whitelist()
def get_dashboard_summary():
    """Native Dashboard cards/charts without fixed currency or accounts."""
    _require_report_manager()
    today = getdate()
    rows = frappe.get_all(
        "Installation Work Order",
        fields=["name", "status", "scheduled_date", "creation"],
    )
    counts = {status: 0 for status in ALL_STATUSES}
    due_today = 0
    overdue = 0
    monthly = {}
    for row in rows:
        if row.status in counts:
            counts[row.status] += 1
        scheduled = getdate(row.scheduled_date) if row.scheduled_date else None
        if scheduled == today and row.status in ("Open", "Assigned", "In Progress"):
            due_today += 1
        if scheduled and scheduled < today and row.status not in ("Closed", "Cancelled"):
            overdue += 1
        created = getdate(row.creation)
        key = created.strftime("%Y-%m")
        monthly[key] = monthly.get(key, 0) + 1
    return {
        "cards": {
            "open": counts["Open"] + counts["Assigned"] + counts["In Progress"],
            "completed": counts["Done - Pending Approval"] + counts["Closed"],
            "due_today": due_today,
            "in_progress": counts["In Progress"],
            "overdue": overdue,
            "total": len(rows),
        },
        "status_counts": counts,
        "monthly": [
            {"month": month, "count": monthly[month]} for month in sorted(monthly)[-12:]
        ],
        "currency": _company_currency(),
    }
