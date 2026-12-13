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


# The native screens are the only Installations UI. Every standard
# DocType list/view route for the app's own DocTypes (and the module
# landing route) redirects to its native equivalent, for every role;
# only the Work Order FORM route (with a document name, or a new
# document) stays, because that form is the work cycle itself.
_NATIVE_WORK_ORDERS = "/desk/installations/installation-native-work-orders"
_NATIVE_ACTIVITY_LOG = "/desk/installations/installation-native-reports/activity"
_ROUTE_PREFIXES = ("desk/installations/", "app/installations/", "desk/", "app/")
# Child tables of the Work Order: istable, no permissions of their
# own, edited only inside the Work Order form. Their standard
# list/form routes are duplicates and redirect to the native list.
_CHILD_DOCTYPE_SLUGS = {
    "installation-work-order-team",
    "installation-work-order-collection",
    "installation-bundle-component",
    "installation-additional-service",
    "installation-sales-item",
    "installation-execution-quantity",
}
_LIST_VIEW_SEGMENTS = {
    "view", "list", "report", "calendar", "kanban", "gantt", "map",
    "tree", "dashboard", "inbox",
}


def _route_slug_and_tail(path):
    """(slug, tail segments) for a Desk route, or (None, [])."""
    from urllib.parse import unquote

    p = unquote(path or "").strip("/ ")
    for prefix in _ROUTE_PREFIXES:
        if p.startswith(prefix):
            rest = p[len(prefix):]
            parts = [part for part in rest.split("/") if part]
            if parts:
                return parts[0], parts[1:]
            return None, []
    return None, []


def _names_from_name_filter(value):
    """Work Order names from a standard list ?name= filter value.

    Accepts a plain name, a JSON list, or the standard
    ["in", ["WO-...", ...]] operator form the Desk generates.
    """
    if not value:
        return []
    text = str(value).strip()
    if text.startswith("["):
        try:
            import json

            parsed = json.loads(text)
        except Exception:
            return []
        if isinstance(parsed, list) and len(parsed) == 2 and isinstance(parsed[1], list):
            return [str(name) for name in parsed[1] if name]
        if isinstance(parsed, list):
            return [str(name) for name in parsed if isinstance(name, str) and name]
        return []
    return [text]


def legacy_route_redirect(path, query=None):
    """Native target for a legacy/standard Installations route.

    Returns None when the route stays (native screens, the Work
    Order form, and every standard ERPNext screen).
    """
    from urllib.parse import quote, unquote

    p = unquote(path or "").strip("/ ")
    # Module landing / workspace routes: no landing page by design.
    if p in (
        "desk/installations",
        "app/installations",
        "desk/installations/installations",
        "app/installations/installations",
        "desk/workspace/installations",
        "app/workspace/installations",
    ):
        return _NATIVE_WORK_ORDERS
    slug, tail = _route_slug_and_tail(p)
    if slug == "installation-work-order":
        if tail and tail[0] not in _LIST_VIEW_SEGMENTS:
            return None  # the form itself (existing or new document)
        names = _names_from_name_filter((query or {}).get("name"))
        if len(names) == 1:
            return (
                "/desk/installations/installation-work-order/"
                + quote(names[0], safe="")
            )
        if names:
            return _NATIVE_WORK_ORDERS + "?names=" + quote(",".join(names), safe=",")
        return _NATIVE_WORK_ORDERS
    if slug in _CHILD_DOCTYPE_SLUGS:
        return _NATIVE_WORK_ORDERS
    if slug == "installation-activity-log":
        # Read-only report only; no standard list or form.
        return _NATIVE_ACTIVITY_LOG
    return None


def _is_work_order_form_path(path):
    slug, tail = _route_slug_and_tail(path)
    return (
        slug == "installation-work-order"
        and bool(tail)
        and tail[0] not in _LIST_VIEW_SEGMENTS
    )
_TECH_ALLOWED_PATHS = (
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
    legacy_target = legacy_route_redirect(req_path, frappe.request.args)
    if legacy_target:
        # Native screens only: standard list/view routes for the
        # app's DocTypes and the module landing route redirect to
        # their native equivalent for every role. The Work Order
        # form route (document name in the path) is untouched.
        raise _DeskRedirect(legacy_target)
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
    if user != "Guest":
        legacy_target = legacy_route_redirect(path, frappe.request.args if frappe.request else None)
        if legacy_target:
            frappe.redirect(legacy_target)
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
