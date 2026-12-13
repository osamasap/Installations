"""Access rules for the clean Installations app.

Identity is the ERPNext Employee linked to the login User. Managers see
all Work Orders, Accounts see Work Orders in their Company scope, and a
pure Installation Technician (technician or driver login) sees only Work
Orders where their Employee is assigned. Everyone else sees nothing.
"""

import frappe
from werkzeug.exceptions import HTTPException


MANAGER_ROLES = ("System Manager", "Installation Manager")
FINANCE_ROLES = {"Accounts User", "Accounts Manager", "System Manager"}


def _is_manager(user):
    if user == "Administrator":
        return True
    return bool(set(frappe.get_roles(user)) & set(MANAGER_ROLES))


def _finance(user=None):
    return bool(FINANCE_ROLES.intersection(frappe.get_roles(user or frappe.session.user)))


def _company_scope(user=None):
    return frappe.get_list("Company", pluck="name", user=user or frappe.session.user)


def employees_for_user(user):
    """Employee names linked to a login User (normally exactly one)."""
    if not user or user in ("Guest", "Administrator"):
        return []
    return frappe.get_all("Employee", filters={"user_id": user}, pluck="name")


def employee_login(employee):
    if not employee:
        return None
    return frappe.db.get_value("Employee", employee, "user_id")


def get_allowed_work_order_names(user=None):
    """Work Order names the user may see.

    Returns None when the user may see all Work Orders (manager),
    otherwise a list of names (possibly empty).
    """
    user = user or frappe.session.user
    if _is_manager(user):
        return None

    if _finance(user):
        companies = _company_scope(user)
        if not companies:
            return []
        return frappe.get_all(
            "Installation Work Order",
            filters={"company": ["in", companies]},
            pluck="name",
        )

    employees = employees_for_user(user)
    if not employees:
        return []
    return frappe.db.sql(
        """
        SELECT DISTINCT parent FROM `tabInstallation Work Order Team`
        WHERE parenttype = 'Installation Work Order' AND parentfield = 'team'
            AND (technician IN %(employees)s OR driver IN %(employees)s
                 OR assistant IN %(employees)s)
        """,
        {"employees": employees},
        pluck=True,
    )


@frappe.whitelist()
def get_work_orders_for_employee(employee):
    """Work Order names where the Employee is assigned in any team slot."""
    if not employee:
        return []
    user = frappe.session.user
    if not (_is_manager(user) or _finance(user) or employee in employees_for_user(user)):
        frappe.throw(frappe._("Not permitted"), frappe.PermissionError)
    allowed = get_allowed_work_order_names(user)
    rows = frappe.db.sql(
        """
        SELECT DISTINCT parent FROM `tabInstallation Work Order Team`
        WHERE parenttype = 'Installation Work Order' AND parentfield = 'team'
            AND (technician = %(employee)s OR driver = %(employee)s
                 OR assistant = %(employee)s)
        """,
        {"employee": employee},
        pluck=True,
    )
    if allowed is None:
        return rows
    allowed_set = set(allowed)
    return [name for name in rows if name in allowed_set]


@frappe.whitelist()
def get_my_roles():
    """Return only the current user's Installations role flags."""
    user = frappe.session.user
    roles = set(frappe.get_roles(user))
    return {
        "user": user,
        "roles": sorted(roles),
        "is_administrator": user == "Administrator",
        "is_manager": _is_manager(user),
        "is_pure_technician": _is_pure_technician(user),
        "is_supervisor": _is_installations_supervisor(user),
        "is_system_manager": "System Manager" in roles,
        "has_technician_role": "Installation Technician" in roles,
        "can_create_sales_invoice": bool(frappe.has_permission("Sales Invoice", "create")),
    }


def date_conditions(field, from_date=None, to_date=None):
    from frappe.utils import getdate

    start = getdate(from_date) if from_date else None
    end = getdate(to_date) if to_date else None
    if start and end and start > end:
        frappe.throw(frappe._("From date must be before or equal to To date."))
    conditions = []
    if start:
        conditions.append((field, ">=", start))
    if end:
        conditions.append((field, "<=", end))
    return conditions


def _employee_names(employee_ids):
    ids = sorted({value for value in employee_ids or [] if value})
    if not ids:
        return {}
    return {
        row.name: row.employee_name or row.name
        for row in frappe.get_all(
            "Employee",
            filters={"name": ["in", ids]},
            fields=["name", "employee_name"],
        )
    }


def _team_by_order(work_order_names):
    if not work_order_names:
        return {}
    team_rows = frappe.db.sql(
        """
        SELECT parent, technician, driver, assistant
        FROM `tabInstallation Work Order Team`
        WHERE parenttype = 'Installation Work Order' AND parentfield = 'team'
            AND parent IN %(names)s ORDER BY parent, idx
        """,
        {"names": list(work_order_names)},
        as_dict=True,
    )
    names = _employee_names(
        employee
        for row in team_rows
        for employee in (row.technician, row.driver, row.assistant)
    )
    result = {}
    for row in team_rows:
        team = result.setdefault(row.parent, [])
        for field, role in (
            ("technician", "Technician"),
            ("driver", "Driver"),
            ("assistant", "Assistant"),
        ):
            employee = row.get(field)
            if employee:
                team.append(
                    {
                        "id": employee,
                        "employee": employee,
                        "name": names.get(employee) or employee,
                        "employee_name": names.get(employee) or employee,
                        "role": role,
                    }
                )
    return result


@frappe.whitelist()
def calendar_events(from_date, to_date):
    """Work Orders in the range for calendar/grid/timeline clients."""
    from frappe.utils import getdate

    start = getdate(from_date) if from_date else None
    end = getdate(to_date) if to_date else None
    if not start or not end or start > end:
        frappe.throw(frappe._("Select a calendar date range."))
    allowed = get_allowed_work_order_names()
    if allowed == []:
        return []
    filters = {"status": ["!=", "Cancelled"]}
    if allowed is not None:
        filters["name"] = ["in", allowed]
    rows = frappe.get_all(
        "Installation Work Order",
        filters=filters,
        fields=[
            "name", "customer", "customer_address", "service_item_name",
            "installation_job_type", "notes", "status", "scheduled_date",
            "scheduled_start_time", "scheduled_end_time", "creation",
        ],
        order_by="scheduled_date asc, name asc",
    )
    team_by_order = _team_by_order([row.name for row in rows])
    out = []
    for row in rows:
        if row.scheduled_date:
            day = getdate(row.scheduled_date)
            start_time = _time_str(row.scheduled_start_time) or "09:00"
            end_time = _time_str(row.scheduled_end_time) or "10:00"
        else:
            day = getdate(row.creation)
            start_time, end_time = "09:00", "10:00"
        if not (start <= day <= end):
            continue
        out.append(
            {
                "name": row.name,
                "work_order": row.name,
                "customer": row.customer,
                "customer_address": row.customer_address or "",
                "service_item_name": row.service_item_name or "",
                "installation_job_type": row.installation_job_type or "",
                "notes": row.notes or "",
                "scheduled_date": str(day),
                "scheduled_start_time": start_time,
                "scheduled_end_time": end_time,
                "status": row.status,
                "team": team_by_order.get(row.name, []),
            }
        )
    return out


def _time_str(value):
    if value is None:
        return None
    if hasattr(value, "strftime"):
        return value.strftime("%H:%M")
    if hasattr(value, "total_seconds"):
        seconds = int(value.total_seconds())
        return f"{seconds // 3600:02d}:{(seconds % 3600) // 60:02d}"
    text = str(value).strip()
    return text[:5] if len(text) >= 5 else text


def find_work_order_conflicts(exclude, starts_on, ends_on, employees):
    """Overlapping Work Orders for any of the given Employees."""
    from datetime import timedelta

    from frappe.utils import get_datetime

    employees = [employee for employee in employees if employee]
    if not employees:
        return []
    day = get_datetime(starts_on).date()
    others = frappe.get_all(
        "Installation Work Order",
        filters={
            "name": ["!=", exclude],
            "status": ["!=", "Cancelled"],
            "scheduled_date": day,
        },
        fields=["name", "scheduled_date", "scheduled_start_time", "scheduled_end_time"],
    )
    team_by_order = _team_by_order([row.name for row in others])
    conflicts = []
    for row in others:
        other_start = get_datetime(
            f"{row.scheduled_date} {_time_str(row.scheduled_start_time) or '09:00'}:00"
        )
        other_end = get_datetime(
            f"{row.scheduled_date} {_time_str(row.scheduled_end_time) or '10:00'}:00"
        )
        if other_end <= other_start:
            other_end = other_start + timedelta(hours=1)
        if not (other_start < get_datetime(ends_on) and get_datetime(starts_on) < other_end):
            continue
        clash = [
            {
                "employee": person["employee"],
                "employee_name": person["employee_name"],
                "role": person["role"],
            }
            for person in team_by_order.get(row.name, [])
            if person["employee"] in employees
        ]
        if clash:
            conflicts.append(
                {
                    "work_order": row.name,
                    "starts_on": str(other_start),
                    "ends_on": str(other_end),
                    "members": clash,
                }
            )
    return conflicts


@frappe.whitelist()
def update_work_order_schedule(work_order, starts_on, ends_on, allow_conflict=0):
    """Manager-only reschedule with Employee conflict detection."""
    from frappe.utils import cint, get_datetime

    if not _is_manager(frappe.session.user):
        frappe.throw(frappe._("Only an Installation Manager can reschedule work orders."))
    doc = frappe.get_doc("Installation Work Order", work_order)
    new_start = get_datetime(starts_on)
    new_end = get_datetime(ends_on)
    if not new_start or not new_end or new_end <= new_start:
        frappe.throw(frappe._("End must be after Start."))
    employees = {
        employee
        for row in doc.get("team") or []
        for employee in (row.get("technician"), row.get("driver"), row.get("assistant"))
        if employee
    }
    conflicts = find_work_order_conflicts(
        doc.name, new_start, new_end, sorted(employees)
    )
    if conflicts and not cint(allow_conflict):
        return {"ok": False, "conflicts": conflicts}
    frappe.db.set_value(
        "Installation Work Order",
        doc.name,
        {
            "scheduled_date": new_start.date(),
            "scheduled_start_time": new_start.strftime("%H:%M:%S"),
            "scheduled_end_time": new_end.strftime("%H:%M:%S"),
        },
    )
    return {"ok": True, "conflicts": conflicts}


def order_query(user=None):
    allowed = get_allowed_work_order_names(user)
    if allowed is None:
        return ""
    if not allowed:
        return "1 = 0"
    names = ", ".join(frappe.db.escape(name) for name in allowed)
    return "`tabInstallation Work Order`.`name` in (" + names + ")"


def _is_pure_technician(user):
    if user in (None, "Guest", "Administrator"):
        return False
    roles = set(frappe.get_roles(user))
    return "Installation Technician" in roles and not _is_manager(user)


_TECH_ALLOWED_PATHS = (
    "app/installation-work-order",
    "desk/installation-work-order",
    "desk/installations/installation-work-order",
    "app/installation-native-work-orders",
    "desk/installations/installation-native-work-orders",
)
_TECH_ALLOWED_PREFIXES = (
    "app/installation-work-order/",
    "desk/installation-work-order/",
    "desk/installations/installation-work-order/",
    "assets/",
    "files/",
    "private/files/",
)


def _is_own_user_form(path, user):
    if not user or user in ("Guest", "Administrator"):
        return False
    from urllib.parse import unquote

    p = unquote(path or "").strip("/ ")
    for prefix in ("app/user/", "desk/user/"):
        if p.startswith(prefix):
            return p[len(prefix):] == user
    return False


def _is_allowed_tech_path(path):
    p = (path or "").strip("/ ")
    if p in ("login", "logout", "api"):
        return True
    return p in _TECH_ALLOWED_PATHS or p.startswith(_TECH_ALLOWED_PREFIXES)


def _is_installations_supervisor(user):
    if user in (None, "Guest", "Administrator"):
        return False
    roles = set(frappe.get_roles(user))
    return "Installation Manager" in roles and "System Manager" not in roles



# A pure technician/driver works only on assigned Installation Work
# Orders. Other business documents are plain values inside that form:
# no list, form, search result, REST resource or generic Desk method may
# open them. Mode of Payment is the one internal lookup needed to record
# a collection; it is searchable in the Work Order, never navigable.
EXTERNAL_LOCKED_DOCTYPES = (
    "Customer", "Payment Entry", "Journal Entry", "Employee", "Company",
    "Item", "Account", "Cost Center", "Warehouse", "Contact", "Address",
    "Installation Activity Log", "User",
)


def external_document_permission(doc, user=None, ptype=None, **kwargs):
    """Deny direct document access outside Work Orders for pure field staff."""
    return not _is_pure_technician(user or frappe.session.user)


def external_document_query(user=None):
    """Empty every external list/search for pure field staff."""
    return "1 = 0" if _is_pure_technician(user or frappe.session.user) else ""


def mode_of_payment_query(user=None):
    if _is_pure_technician(user or frappe.session.user):
        return "`tabMode of Payment`.`enabled` = 1"
    return ""


_TECH_APP_METHODS = {
    "installations.installations.api.native_screens.get_native_context",
    "installations.installations.api.native_screens.get_work_orders_list",
    "installations.installations.api.native_screens.get_work_order_native_context",
    "installations.installations.api.native_screens.get_my_notifications",
    "installations.installations.api.native_screens.mark_notification_read",
    "installations.installations.api.native_screens.mark_all_notifications_read",
    "installations.installations.api.technician_notifications.get_my_notifications",
    "installations.installations.api.technician_notifications.mark_notification_read",
    "installations.installations.api.technician_notifications.mark_all_notifications_read",
    "installations.installations.api.visit_summary.get_visit_panel",
    "installations.installations.api.visit_summary.record_collection",
    "installations.installations.api.geocoding.resolve_location_link",
    "installations.installations.api.schedule_access.get_my_roles",
    "installations.installations.api.schedule_access.get_work_orders_for_employee",
    "installations.installations.api.employee_assignment.get_my_employee",
    "installations.installations.api.device_tokens.register_device_token",
    "installations.installations.api.collection_payments.get_my_custody_balance",
    "installations.installations.api.work_order.get_work_orders_for_map",
    "installations.installations.api.work_order.get_unlocated_work_order_count",
    "installations.installations.api.work_order.get_open_work_order_count",
    "installations.installations.api.work_order.get_work_orders_for_schedule",
}

_TECH_INTERNAL_METHODS = {
    "login",
    "logout",
    "frappe.auth.get_logged_user",
    "frappe.sessions.get_boot_assets_json",
    "frappe.desk.doctype.notification_log.notification_log.get_notification_logs",
    # Desk boot/refresh housekeeping: blocking these showed the
    # lockdown message as a toast on every normal page refresh.
    "frappe.sessions.clear",
    "frappe.core.doctype.session_default_settings.session_default_settings.get_session_default_values",
    "frappe.desk.desktop.get_installed_apps",
    "frappe.desk.desktop.get_desktop_page",
    "frappe.desk.doctype.tag.tag.get_tags",
    "frappe.desk.doctype.tag.tag.get_tags_list_for_awesomebar",
    "frappe.desk.doctype.notification_log.notification_log.mark_all_as_read",
    "frappe.desk.notifications.get_notification_info",
    "frappe.desk.doctype.route_history.route_history.deferred_insert",
    "frappe.desk.doctype.dock.dock.get_app_dock_layer",
    "frappe.utils.change_log.show_update_popup",
    "frappe.utils.change_log.update_last_known_versions",
    "frappe.desk.doctype.note.note.mark_as_seen",
    "frappe.desk.doctype.note.note.reset_notes",
    "frappe.core.doctype.user.user.get_email_awaiting",
    "frappe.core.api.file.get_max_file_size",
    "frappe.geo.country_info.get_country_timezone_info",
    "frappe.email.doctype.email_template.email_template.get_email_templates",
    "frappe.email.doctype.email_template.email_template.get_email_template",
    "frappe.email.get_contact_list",
    "frappe.email.get_recipient_avatars",
}

# Generic Desk/client methods are allowed only when their document scope
# is the Installation Work Order itself. This keeps form load/save,
# workflow, print, Email and Remind Me working without opening a route
# to Customer, Sales Order, Employee, Item, vouchers or any other DocType.
_TECH_WORK_ORDER_METHODS = {
    "frappe.desk.form.load.getdoc",
    "frappe.desk.form.load.get_docinfo",
    "frappe.desk.form.load.get_communications",
    "frappe.desk.form.load.get_attachments",
    "frappe.desk.form.load.get_filtered_attachments",
    "frappe.desk.form.load.get_user_info_for_viewers",
    "frappe.desk.form.save.savedocs",
    "frappe.desk.form.save.cancel",
    "frappe.desk.form.save.discard",
    "frappe.model.workflow.get_transitions",
    "frappe.model.workflow.apply_workflow",
    "frappe.model.workflow.can_cancel_document",
    "frappe.client.get",
    "frappe.client.get_list",
    "frappe.client.get_value",
    "frappe.client.get_count",
    "frappe.client.save",
    "frappe.client.insert",
    "frappe.client.submit",
    "frappe.client.cancel",
    "frappe.client.delete",
    "frappe.client.set_value",
    "frappe.client.get_doc_permissions",
    "frappe.client.is_document_amended",
    "frappe.desk.reportview.get",
    "frappe.desk.reportview.get_list",
    "frappe.desk.reportview.get_sidebar_stats",
    "frappe.desk.reportview.export_query",
    "frappe.desk.reportview.delete_items",
    "frappe.desk.listview.get_list_settings",
    "frappe.desk.listview.get_group_by_count",
    "frappe.desk.form.utils.get_next",
    "frappe.desk.form.utils.add_comment",
    "frappe.desk.form.utils.remove_attach",
    "frappe.desk.form.document_follow.update_follow",
    "frappe.www.printview.get_html_and_style",
    "frappe.utils.print_format.download_pdf",
    "frappe.core.doctype.access_log.access_log.make_access_log",
    "frappe.core.doctype.submission_queue.submission_queue.get_latest_submissions",
    "frappe.automation.doctype.reminder.reminder.create_new_reminder",
    "frappe.core.doctype.communication.email.make",
}

_TECH_META_DOCTYPES = {
    "Installation Work Order",
    "Installation Work Order Team",
    "Installation Work Order Collection",
    "Installation Execution Quantity",
    "Installation Sales Item",
    "Installation Bundle Component",
    "Installation Additional Service",
    "Mode of Payment",
}


def _request_values():
    values = {}
    try:
        values.update(dict(frappe.form_dict or {}))
    except Exception:
        pass
    request = getattr(frappe.local, "request", None)
    if request is not None:
        try:
            values.update(request.args.to_dict())
        except Exception:
            pass
        try:
            values.update(request.form.to_dict())
        except Exception:
            pass
        try:
            body = request.get_json(silent=True)
            if isinstance(body, dict):
                values.update(body)
        except Exception:
            pass
    return values


def _parsed_request_doc(values):
    doc = values.get("doc") or values.get("docs")
    if isinstance(doc, str):
        try:
            import json

            doc = json.loads(doc)
        except Exception:
            return None
    if isinstance(doc, list):
        return doc[0] if doc and isinstance(doc[0], dict) else None
    return doc if isinstance(doc, dict) else None


def _request_doctype(values):
    doc = _parsed_request_doc(values)
    if doc and doc.get("doctype"):
        return doc.get("doctype")
    for key in (
        "doctype", "dt", "reference_doctype", "reminder_doctype",
        "attached_to_doctype", "parenttype", "doc_type",
    ):
        if values.get(key):
            return values.get(key)
    return None


def _pure_technician_api_allowed(path):
    from urllib.parse import unquote

    p = unquote(path or "").strip("/")
    values = _request_values()
    method = None
    if p.startswith("api/method/"):
        method = p[len("api/method/"):]
    elif p.startswith("api/v2/method/"):
        method = p[len("api/v2/method/"):]
    elif values.get("cmd"):
        method = values.get("cmd")
    elif p.startswith("api/resource/"):
        return p[len("api/resource/"):].split("/", 1)[0] == "Installation Work Order"
    elif p.startswith("api/v2/document/"):
        return p[len("api/v2/document/"):].split("/", 1)[0] == "Installation Work Order"
    elif p.startswith("api/"):
        return False
    else:
        return True

    if method in _TECH_APP_METHODS or method in _TECH_INTERNAL_METHODS:
        return True
    if method == "frappe.desk.desk_page.getpage":
        return values.get("name") == "installation-native-work-orders"
    if method == "frappe.desk.form.load.getdoctype":
        return _request_doctype(values) in _TECH_META_DOCTYPES
    if method in ("frappe.desk.search.search_link", "frappe.desk.search.get_link_title"):
        return _request_doctype(values) == "Mode of Payment"
    if method in (
        "frappe.model.utils.user_settings.get",
        "frappe.model.utils.user_settings.save",
    ):
        return _request_doctype(values) in (None, "", "__global", "Installation Work Order")
    if method == "upload_file":
        return _request_doctype(values) in (None, "", "Installation Work Order")
    if method in _TECH_WORK_ORDER_METHODS:
        return _request_doctype(values) == "Installation Work Order"
    return False


_SUPERVISOR_ALLOWED_PATHS = (
    "desk/installations/installation-native-work-orders",
    "desk/installations/installation-native-schedule",
    "desk/installations/installation-native-reports",
    "desk/installations/installation-native-dashboard",
    "app/installation-native-work-orders",
    "app/installation-native-schedule",
    "app/installation-native-reports",
    "app/installation-native-dashboard",
    "desk/installation-work-order",
    "desk/installations/installation-work-order",
    "app/installation-work-order",
)
_SUPERVISOR_ALLOWED_PREFIXES = (
    "desk/installations/installation-native-reports/",
    "app/installation-native-reports/",
    "desk/installation-work-order/",
    "desk/installations/installation-work-order/",
    "app/installation-work-order/",
    "api/",
    "assets/",
    "files/",
    "private/files/",
)


def _is_allowed_supervisor_path(path):
    p = (path or "").strip("/ ")
    if p in ("login", "logout", "api"):
        return True
    return p in _SUPERVISOR_ALLOWED_PATHS or p.startswith(_SUPERVISOR_ALLOWED_PREFIXES)


def technician_desk_guard():
    """Server-side navigation/API guard for technician/supervisor roles.

    Pure technicians/drivers may reach only their assigned Work Orders
    and the internal methods those screens need. Direct Desk routes to
    any other DocType redirect to the Work Orders list; direct REST or
    generic Desk API calls for another DocType are refused. Supervisors
    keep the Installations section exactly as before.
    """
    user = frappe.session.user
    if user == "Guest":
        return
    req_path = (frappe.request.path or "").strip("/")
    if _is_pure_technician(user):
        if req_path.startswith("api/") or frappe.form_dict.get("cmd"):
            if not _pure_technician_api_allowed(req_path):
                frappe.throw(
                    frappe._(
                        "Technicians and drivers can only open their assigned work orders."
                    ),
                    frappe.PermissionError,
                )
            return
        if req_path == "printview":
            if _request_doctype(_request_values()) == "Installation Work Order":
                return
            raise _DeskRedirect("/desk/installations/installation-native-work-orders")
        if not _is_allowed_tech_path(req_path):
            raise _DeskRedirect("/desk/installations/installation-native-work-orders")
    elif _is_installations_supervisor(user):
        if not req_path.startswith(("app/", "desk")):
            return
        if _is_own_user_form(req_path, user):
            return
        if not _is_allowed_supervisor_path(req_path):
            raise _DeskRedirect("/desk/installations/installation-native-work-orders")


class _DeskRedirect(HTTPException):
    code = 302

    def __init__(self, location):
        super().__init__()
        self.location = location

    def get_response(self, environ=None):
        from werkzeug.wrappers import Response

        return Response("", status=self.code, headers={"Location": self.location})


def root_home_redirect(path):
    """Redirect root/lockdown users to the native Work Orders screen."""
    from frappe.website.path_resolver import resolve_path
    from frappe.website.utils import get_home_page

    user = frappe.session.user
    if user != "Guest" and _is_pure_technician(user):
        if not _is_allowed_tech_path(path):
            frappe.redirect("/desk/installations/installation-native-work-orders")
        return resolve_path(path)
    if user != "Guest" and _is_installations_supervisor(user):
        if not _is_allowed_supervisor_path(path):
            frappe.redirect("/desk/installations/installation-native-work-orders")
        return resolve_path(path)
    if path.strip("/ ") in ("", "index") and user != "Guest":
        home = get_home_page()
        if home and home.strip("/") not in ("", "index"):
            frappe.redirect("/" + home.strip("/"))
    return resolve_path(path)


def technician_home_page(user):
    if user == "Administrator":
        return None
    roles = set(frappe.get_roles(user))
    if "Installation Technician" in roles and not _is_manager(user):
        return "/desk/installations/installation-native-work-orders"
    if "Installation Manager" in roles and "System Manager" not in roles:
        # Work Orders is the module landing screen for managers and
        # supervisors, ahead of Schedule in the sidebar.
        return "/desk/installations/installation-native-work-orders"
    return None


def order_permission(doc, user=None, permission_type=None, **kwargs):
    allowed = get_allowed_work_order_names(user)
    return allowed is None or doc.name in allowed
