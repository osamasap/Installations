"""Native Desk screen APIs for the clean Installations app.

These endpoints are additive during the Stage 6 build: the current fsm
Studio routes keep using their existing APIs, while native Desk Pages use
Employee identity first.  Legacy Team Member references are read only as a
temporary fallback on fsm, where the Employee link fields added in Stage 3
are not populated yet.  No endpoint creates accounts or master data.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

from installations.installations.setup.designations import (
    COLLECTOR_DESIGNATIONS,
    INSTALLATION_DESIGNATIONS,
    SLOT_DESIGNATIONS,
)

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
    ("technician", "Technician", "technician_employee"),
    ("driver", "Driver", "driver_employee"),
    ("assistant", "Assistant", "assistant_employee"),
)
COLLECTIONS_ACCOUNT_FIELD = "custom_default_technician_custody_account"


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


def _legacy_members_for_user(user=None):
    """Temporary fsm fallback; absent DocType means clean-app mode."""
    if not frappe.db.exists("DocType", "Installation Team Member"):
        return []
    user = user or frappe.session.user
    members = set(
        frappe.get_all(
            "Installation Team Member", filters={"login_user": user}, pluck="name"
        )
    )
    employee = _my_employee(user)
    if employee:
        members.update(
            frappe.get_all(
                "Installation Team Member",
                filters={"employee": employee.name},
                pluck="name",
            )
        )
    return sorted(members)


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


def _legacy_member_map(member_ids):
    ids = sorted({value for value in member_ids or [] if value})
    if not ids or not frappe.db.exists("DocType", "Installation Team Member"):
        return {}
    fields = ["name", "member_name", "role"]
    if frappe.db.has_column("Installation Team Member", "employee"):
        fields.append("employee")
    return {
        row.name: row
        for row in frappe.get_all(
            "Installation Team Member", filters={"name": ["in", ids]}, fields=fields
        )
    }


def _team_rows(work_order_names=None):
    filters = {"parenttype": "Installation Work Order", "parentfield": "team"}
    if work_order_names is not None:
        if not work_order_names:
            return []
        filters["parent"] = ["in", list(work_order_names)]
    fields = ["parent", "idx", "notes"]
    meta = frappe.get_meta("Installation Work Order Team")
    for legacy_field, _role, employee_field in SLOT_FIELDS:
        if meta.has_field(legacy_field):
            fields.extend([legacy_field, legacy_field + "_name"])
        if meta.has_field(employee_field):
            fields.append(employee_field)
    return frappe.get_all(
        "Installation Work Order Team",
        filters=filters,
        fields=fields,
        order_by="parent asc, idx asc",
    )


def assignments_for_orders(work_order_names):
    """Return {work_order: [{employee, employee_name, role, designation}]}.

    Employee links win.  On fsm, an unpopulated Employee link falls back to
    the legacy member's linked Employee, and finally to the legacy member id
    and display name so the preview remains truthful before cutover.
    """
    rows = _team_rows(work_order_names)
    employee_ids = []
    member_ids = []
    for row in rows:
        for legacy_field, _role, employee_field in SLOT_FIELDS:
            if row.get(employee_field):
                employee_ids.append(row.get(employee_field))
            if row.get(legacy_field):
                member_ids.append(row.get(legacy_field))
    members = _legacy_member_map(member_ids)
    for member in members.values():
        if member.get("employee"):
            employee_ids.append(member.get("employee"))
    employees = _employee_map(employee_ids)

    result = {name: [] for name in work_order_names or []}
    seen = {name: set() for name in result}
    for row in rows:
        parent = row.parent
        result.setdefault(parent, [])
        seen.setdefault(parent, set())
        for legacy_field, role, employee_field in SLOT_FIELDS:
            employee_id = row.get(employee_field)
            member_id = row.get(legacy_field)
            member = members.get(member_id)
            if not employee_id and member:
                employee_id = member.get("employee")
            if not employee_id and not member_id:
                continue
            identity = employee_id or member_id
            key = (identity, role)
            if key in seen[parent]:
                continue
            seen[parent].add(key)
            employee = employees.get(employee_id)
            result[parent].append(
                {
                    "employee": employee_id,
                    "legacy_member": member_id,
                    "employee_name": (
                        employee.employee_name
                        if employee
                        else row.get(legacy_field + "_name")
                        or (member.member_name if member else None)
                        or identity
                    ),
                    "role": role,
                    "designation": (
                        employee.designation
                        if employee
                        else SLOT_DESIGNATIONS[legacy_field]
                    ),
                }
            )
    return result


def _allowed_work_order_names(user=None):
    """None for managers, otherwise assigned Work Order names only."""
    user = user or frappe.session.user
    if _is_manager(user):
        return None
    if not _is_pure_technician(user):
        return []
    employee = _my_employee(user)
    members = _legacy_members_for_user(user)
    if not employee and not members:
        return []
    conditions = []
    params = {}
    if employee:
        conditions.append(
            "(technician_employee=%(employee)s OR driver_employee=%(employee)s "
            "OR assistant_employee=%(employee)s)"
        )
        params["employee"] = employee.name
    if members:
        conditions.append(
            "(technician IN %(members)s OR driver IN %(members)s "
            "OR assistant IN %(members)s)"
        )
        params["members"] = tuple(members)
    if not conditions:
        return []
    return frappe.db.sql(
        """
        SELECT DISTINCT parent
        FROM `tabInstallation Work Order Team`
        WHERE parenttype='Installation Work Order' AND parentfield='team'
          AND ({})
        """.format(" OR ".join(conditions)),
        params,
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
    if employee.designation not in COLLECTOR_DESIGNATIONS:
        return None
    company = employee.company or frappe.db.get_default("company")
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
        "can_create_work_order": bool(
            _is_manager() and frappe.has_permission("Installation Work Order", "create")
        ),
        "employee": employee,
        "setup_required": bool(_is_pure_technician() and not employee),
        "custody": _custody_payload(),
    }


@frappe.whitelist()
def get_work_orders_list(
    search=None,
    status=None,
    employee=None,
    from_date=None,
    to_date=None,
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
    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    rows = frappe.db.sql(
        """
        SELECT name, status, customer, service_item, service_item_name,
               scheduled_date, sales_order, installation_company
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
                or person.get("legacy_member") == employee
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
        row.team = ", ".join(person["employee_name"] for person in people)
        row.team_people = people
        row.service_item_display = row.service_item_name or row.service_item or ""
    return {
        "rows": page,
        "total": total,
        "employees": _employee_filter_options(),
        "context": get_native_context(),
    }


def _employee_filter_options():
    rows = frappe.get_all(
        "Employee",
        filters={
            "status": "Active",
            "designation": ["in", list(INSTALLATION_DESIGNATIONS)],
        },
        fields=["name", "employee_name", "designation", "company"],
        order_by="employee_name asc, name asc",
    )
    # Temporary fsm preview fallback: assigned legacy people without an
    # Employee record still need to be filterable until cutover.
    if frappe.db.exists("DocType", "Installation Team Member"):
        known = {row.name for row in rows}
        for member in frappe.get_all(
            "Installation Team Member",
            fields=["name", "member_name", "role", "employee"],
            order_by="member_name asc",
        ):
            if member.employee and member.employee in known:
                continue
            rows.append(
                frappe._dict(
                    name=member.employee or member.name,
                    employee_name=member.member_name or member.name,
                    designation=SLOT_DESIGNATIONS.get((member.role or "").lower(), ""),
                    company=None,
                    legacy_member=member.name,
                )
            )
    return rows


@frappe.whitelist()
def get_my_notifications():
    """Reuse the existing Notification Log source; no duplicate bell data."""
    from installations.installations.api.technician_notifications import (
        get_my_notifications as _get_my_notifications,
    )

    return _get_my_notifications()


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

    The slot determines the fixed designation server-side, so no designation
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
    designation = SLOT_DESIGNATIONS.get(slot)
    if not designation:
        frappe.throw(_("Unknown installation assignment slot."))
    company = filters.get("company") or frappe.db.get_default("company")
    if not company or not frappe.db.exists("Company", company):
        frappe.throw(_("A valid company is required for assignment candidates."))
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
        SELECT name, employee_name
        FROM `tabEmployee`
        WHERE {}
        ORDER BY employee_name ASC, name ASC
        LIMIT %(start)s, %(page_len)s
        """.format(" AND ".join(conditions)),
        params,
    )


@frappe.whitelist()
def get_work_order_native_context(work_order):
    """Role, custody and Employee mapping data for the native detail form."""
    doc = frappe.get_doc("Installation Work Order", work_order)
    doc.check_permission("read")
    assignments = assignments_for_orders([doc.name]).get(doc.name, [])
    legacy_to_employee = {
        person["legacy_member"]: person["employee"]
        for person in assignments
        if person.get("legacy_member") and person.get("employee")
    }
    # Collection and execution rows may reference a legacy person who is no
    # longer in the team table; map those too for display during transition.
    legacy_ids = set()
    for row in doc.get("collections") or []:
        if row.get("collector"):
            legacy_ids.add(row.collector)
    for row in doc.get("execution_quantities") or []:
        if row.get("team_member"):
            legacy_ids.add(row.team_member)
    for member_id, member in _legacy_member_map(legacy_ids).items():
        if member.get("employee"):
            legacy_to_employee[member_id] = member.employee
    employee_to_legacy = {employee: member for member, employee in legacy_to_employee.items()}
    return {
        "context": get_native_context(),
        "assignments": assignments,
        "legacy_to_employee": legacy_to_employee,
        "employee_to_legacy": employee_to_legacy,
        "company": doc.get("installation_company") or frappe.db.get_default("company"),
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


@frappe.whitelist()
def get_schedule(from_date=None, to_date=None, search=None, status=None, employee=None):
    """Native schedule data for Map/Calendar/Grid/Timeline/Gantt.

    Manager/supervisor only.  Resources are active Employees with one of
    the four fixed installation designations, plus temporary legacy-only
    people on fsm so existing assignments remain visible before cutover.
    """
    _require_schedule_manager()
    from_date = _parse_date(from_date) or getdate()
    to_date = _parse_date(to_date) or from_date
    if from_date > to_date:
        frappe.throw(_("From date must be before or equal to To date."))
    if status and status not in ALL_STATUSES:
        frappe.throw(_("Unknown work order status."))

    rows = frappe.get_all(
        "Installation Work Order",
        filters={"status": ["!=", "Cancelled"]},
        fields=[
            "name", "customer", "customer_address", "customer_phone",
            "service_item", "service_item_name", "installation_job_type",
            "notes", "status", "scheduled_date", "scheduled_start_time",
            "scheduled_end_time", "location", "creation", "sales_order",
        ],
        order_by="scheduled_date asc, scheduled_start_time asc, name asc",
    )
    events = []
    for row in rows:
        day = getdate(row.scheduled_date) if row.scheduled_date else getdate(row.creation)
        if not (from_date <= day <= to_date):
            continue
        if status and row.status != status:
            continue
        row.scheduled_date = str(day)
        row.scheduled_start_time = _time_label(row.scheduled_start_time, "09:00")
        row.scheduled_end_time = _time_label(row.scheduled_end_time, "10:00")
        row.coordinates = _coordinates(row.location)
        row.pop("location", None)
        events.append(row)

    assignments = assignments_for_orders([row.name for row in events])
    query = (search or "").strip().lower()
    filtered = []
    for row in events:
        team = assignments.get(row.name, [])
        row.team = team
        if employee and not any(
            person.get("employee") == employee or person.get("legacy_member") == employee
            for person in team
        ):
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
        "can_reschedule": True,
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
    my_ids = {
        person.get("employee") or person.get("legacy_member") for person in my_people
    }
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
                if (person.get("employee") or person.get("legacy_member")) in my_ids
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
