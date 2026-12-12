"""Who may see what on the Installations schedule page.

- A manager (Administrator, System Manager, or the Installation Manager
  role) sees every Installation Work Order.
- An installation team member (Technician, Driver or Assistant) sees only
  the Installation Work Orders where they are in the Work Order's team
  table (their Installation Team Member is linked to their Employee,
  which ties to their User).
- Anyone else sees nothing.
- Within the scope, open AND closed orders are both visible.
"""

import frappe
from werkzeug.exceptions import HTTPException


MANAGER_ROLES = ("System Manager", "Installation Manager")


def _is_manager(user):
	if user == "Administrator":
		return True
	return bool(set(frappe.get_roles(user)) & set(MANAGER_ROLES))


FINANCE_ROLES = {"Accounts User", "Accounts Manager", "System Manager"}


def _finance(user=None):
	return bool(FINANCE_ROLES.intersection(frappe.get_roles(user or frappe.session.user)))


def _company_scope(user=None):
	return frappe.get_list("Company", pluck="name", user=user or frappe.session.user)


def get_member_login(member):
        doc = frappe.db.get_value("Installation Team Member", member, ["employee", "login_user"], as_dict=True)
        if not doc:
                return None
        return doc.login_user or (frappe.db.get_value("Employee", doc.employee, "user_id") if doc.employee else None)


def team_members_for_user(user):
        employees = frappe.get_all("Employee", filters={"user_id": user}, pluck="name")
        direct = frappe.get_all("Installation Team Member", filters={"login_user": user}, pluck="name")
        if not employees:
                return direct
        inherited = frappe.get_all("Installation Team Member",
                filters={"employee": ["in", employees]}, fields=["name", "login_user"])
        return list(set(direct) | {row.name for row in inherited if not row.login_user})


def get_allowed_work_order_names(user=None):
	"""Installation Work Order names the user may see on the schedule page.

	Returns None when the user may see ALL work orders (manager),
	otherwise a list of work order names (possibly empty).
	"""
	user = user or frappe.session.user
	if _is_manager(user):
		return None

	allowed = set()

	members = team_members_for_user(user)
	if members:
		# Work Orders where this member is in the team table (any of the
		# three columns: Technician, Driver or Assistant).
		team_orders = frappe.db.sql(
			"""
			SELECT DISTINCT parent FROM `tabInstallation Work Order Team`
			WHERE parenttype = 'Installation Work Order' AND parentfield = 'team'
				AND (technician IN %(members)s OR driver IN %(members)s OR assistant IN %(members)s)
			""",
			{"members": members},
			pluck=True,
		)
		allowed.update(team_orders)

	return sorted(allowed)


@frappe.whitelist()
def get_work_orders_for_member(member):
	"""Work Order names where the member is on the team (any column).

	Used by the Work Order list's Team Member picker: the team is one
	row with three Link columns, so a single child-table field filter
	cannot match all three columns.
	"""
	if not member:
		return []
	return frappe.db.sql(
		"""
		SELECT DISTINCT parent FROM `tabInstallation Work Order Team`
		WHERE parenttype = 'Installation Work Order' AND parentfield = 'team'
			AND (technician = %(member)s OR driver = %(member)s OR assistant = %(member)s)
		""",
		{"member": member},
		pluck=True,
	)


@frappe.whitelist()
def get_my_roles():
	"""Return the current user's Installations role flags (read-only).

	The Studio Work Order page calls this once on load to apply the
	Desk's role-based rules client-side (tab visibility, workflow
	allow_edit, team/approval locking, the invoice button, the lockdown
	Logout button). The flags reuse the same helpers as the Desk
	lockdown (_is_manager, _is_pure_technician,
	_is_installations_supervisor), so the definitions match the Desk
	exactly. Returns only the CURRENT user's own roles — nothing about
	anyone else.
	"""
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


@frappe.whitelist()
def calendar_events(from_date, to_date):
    """Work Orders in the range, one row per Work Order.

    The Calendar, Grid and Team Timeline views read Work Orders
    directly (no Appointment DocType any more — Osama, 2026-11-27):
    each row carries the Work Order's customer, status, scheduled
    date/times and team. An unscheduled Work Order shows on its
    creation date, 09:00-10:00, the same default the Map uses.
    The Resource Gantt view also reads the customer address, service
    name, job type and notes for its details popup.
    """
    from frappe.utils import add_days, get_datetime, getdate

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
        fields=["name", "customer", "customer_address", "service_item_name", "installation_job_type", "notes", "status", "scheduled_date", "scheduled_start_time", "scheduled_end_time", "creation"],
        order_by="scheduled_date asc, name asc",
    )
    if not rows:
        return []
    # Team members per Work Order (all team rows, all three columns).
    team_rows = frappe.db.sql(
        """
        SELECT parent, technician, driver, assistant FROM `tabInstallation Work Order Team`
        WHERE parenttype = 'Installation Work Order' AND parentfield = 'team'
            AND parent IN %(names)s ORDER BY parent, idx
        """,
        {"names": [row.name for row in rows]},
        as_dict=True,
    )
    member_ids = {
        member
        for row in team_rows
        for member in (row.technician, row.driver, row.assistant)
        if member
    }
    member_names = {
        row.name: row.member_name
        for row in frappe.get_all(
            "Installation Team Member",
            filters={"name": ["in", sorted(member_ids)]} if member_ids else {"name": ["=", ""]},
            fields=["name", "member_name"],
        )
    }
    team_by_order = {}
    for row in team_rows:
        team = team_by_order.setdefault(row.parent, [])
        for field, role in (
            ("technician", "Technician"),
            ("driver", "Driver"),
            ("assistant", "Assistant"),
        ):
            member = row.get(field)
            if member:
                team.append({"id": member, "name": member_names.get(member) or member, "role": role})
    out = []
    for row in rows:
        if row.scheduled_date:
            day = getdate(row.scheduled_date)
            start_time = _time_str(row.scheduled_start_time) or "09:00"
            end_time = _time_str(row.scheduled_end_time) or "10:00"
        else:
            # Unscheduled: show on the creation date, 09:00-10:00.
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
    """A Time field value (time, timedelta or string) as "HH:MM"."""
    if value is None:
        return None
    if hasattr(value, "strftime"):
        return value.strftime("%H:%M")
    if hasattr(value, "total_seconds"):
        seconds = int(value.total_seconds())
        return f"{seconds // 3600:02d}:{(seconds % 3600) // 60:02d}"
    text = str(value).strip()
    parts = text.split(":")
    if len(parts) == 2:
        return text
    return text


def find_work_order_conflicts(exclude, starts_on, ends_on, members):
    """Other (non-cancelled) Work Orders overlapping [starts_on, ends_on)
    for any of the given team members.

    Returns [{work_order, starts_on, ends_on,
    members: [{member, member_name, role}]}].
    """
    from frappe.utils import get_datetime

    members = [member for member in members if member]
    if not members:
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
    if not others:
        return []
    team_rows = frappe.db.sql(
        """
        SELECT parent, technician, driver, assistant FROM `tabInstallation Work Order Team`
        WHERE parenttype = 'Installation Work Order' AND parentfield = 'team'
            AND parent IN %(names)s
        """,
        {"names": [row.name for row in others]},
        as_dict=True,
    )
    member_ids = {
        member
        for row in team_rows
        for member in (row.technician, row.driver, row.assistant)
        if member
    }
    member_names = {
        row.name: row.member_name
        for row in frappe.get_all(
            "Installation Team Member",
            filters={"name": ["in", sorted(member_ids)]} if member_ids else {"name": ["=", ""]},
            fields=["name", "member_name"],
        )
    }
    team_by_order = {}
    for row in team_rows:
        team = team_by_order.setdefault(row.parent, [])
        for field, role in (
            ("technician", "Technician"),
            ("driver", "Driver"),
            ("assistant", "Assistant"),
        ):
            member = row.get(field)
            if member:
                team.append({"member": member, "member_name": member_names.get(member) or member, "role": role})
    conflicts = []
    for row in others:
        other_start = get_datetime(f"{row.scheduled_date} {_time_str(row.scheduled_start_time) or '09:00'}:00")
        other_end = get_datetime(f"{row.scheduled_date} {_time_str(row.scheduled_end_time) or '10:00'}:00")
        if other_end <= other_start:
            from datetime import timedelta

            other_end = other_start + timedelta(hours=1)
        if not (other_start < get_datetime(ends_on) and get_datetime(starts_on) < other_end):
            continue
        clash = [person for person in team_by_order.get(row.name, []) if person["member"] in members]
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
    """Move a Work Order to a new scheduled date/time. Managers only.

    This is the drag-to-reschedule endpoint (the Team Timeline drags
    the Work Order itself now — there is no Appointment any more).
    When the new time overlaps another Work Order of the same team
    member and allow_conflict is not set, nothing is saved and the
    conflicts are returned so the caller can warn and ask for
    confirmation first.
    """
    from frappe.utils import cint, get_datetime

    if not _is_manager(frappe.session.user):
        frappe.throw(frappe._("Only an Installation Manager can reschedule work orders."))
    doc = frappe.get_doc("Installation Work Order", work_order)
    new_start = get_datetime(starts_on)
    new_end = get_datetime(ends_on)
    if not new_start or not new_end or new_end <= new_start:
        frappe.throw(frappe._("End must be after Start."))
    members = {
        member
        for row in doc.get("team") or []
        for member in (row.get("technician"), row.get("driver"), row.get("assistant"))
        if member
    }
    conflicts = find_work_order_conflicts(doc.name, new_start, new_end, sorted(members))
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
    """True for a field technician/driver and nobody else.

    A pure technician/driver holds the Installation Technician role
    (both technicians and drivers use this one role) and is NOT a
    manager (Administrator, System Manager, Installation Manager).
    The Administrator holds ALL roles including Installation
    Technician, so the manager check must come first.
    """
    if user in (None, "Guest", "Administrator"):
        return False
    roles = set(frappe.get_roles(user))
    return "Installation Technician" in roles and not _is_manager(user)


# Paths a pure technician/driver may open. Everything else redirects
# to the Work Order list. The Work Order list and any Work Order form
# (both the /app/... Desk route and the /desk/... home-page form) are
# allowed; login/logout and backend/static paths must never redirect
# or the Desk and its API calls break.
_TECH_ALLOWED_PATHS = (
    "app/installation-work-order",
    "desk/installations/installation-work-order",
    # The Desk ALSO serves the Work Order list at /desk/<doctype>
    # (without the workspace segment) — the URL Firefox normalises
    # to. Without this the guard redirects /app/... -> /desk/... ->
    # /app/... in an infinite loop ("The page isn't redirecting
    # properly", 2026-11-30).
    "desk/installation-work-order",
)
_TECH_ALLOWED_PREFIXES = (
    "app/installation-work-order/",
    "desk/installations/installation-work-order/",
    "desk/installation-work-order/",
    # Studio `fsm` app (2026-12-10): the Installations module's own
    # published Studio pages (Work Order form, reports). A technician
    # must be able to open /fsm/work-order/<name> directly; without
    # this the website_path_resolver redirects them to the Desk list.
    # Data on these pages stays permission-checked server-side
    # (order_permission, get_my_roles). This does NOT grant the Studio
    # builder (/studio/) or Desk access.
    "fsm/",
    "dev/fsm/",
    "api/",
    "assets/",
    "files/",
    "private/files/",
)


def _is_own_user_form(path, user):
    """True when the path is the signed-in user's OWN User form.

    A pure technician/driver (and a supervisor) may open their own
    User form (/app/user/<own email>) to change their language, time
    zone or password — the site default is Arabic, but each user may
    switch if they want. They may NOT open the User list or any
    other user's form. The User name IS the email, so compare the
    last segment (URL-decoded) to the session user exactly.
    """
    if not user or user in ("Guest", "Administrator"):
        return False
    from urllib.parse import unquote

    p = unquote(path or "").strip("/ ")
    for prefix in ("app/user/", "desk/user/"):
        if p.startswith(prefix):
            return p[len(prefix):] == user
    return False


def _is_allowed_tech_path(path):
    """True when a pure technician/driver may open this (stripped) path.

    NOTE: the root ("" / "index") is deliberately NOT allowed — a pure
    technician hitting the root is redirected to the Work Order list
    (their home), not shown the blank Desktop.
    """
    p = path.strip("/ ")
    if p in ("login", "logout", "api"):
        return True
    if p in _TECH_ALLOWED_PATHS:
        return True
    return p.startswith(_TECH_ALLOWED_PREFIXES)


def _is_installations_supervisor(user):
    """True for an Installations supervisor/manager and nobody else.

    A supervisor holds the Installation Manager role and is NOT the
    Administrator and NOT a System Manager. Role-based, NOT per-user:
    any User with the Installation Manager role gets the
    Installations-only restriction automatically. The Administrator
    holds ALL roles including Installation Manager, so the exclusion
    must come first.
    """
    if user in (None, "Guest", "Administrator"):
        return False
    roles = set(frappe.get_roles(user))
    if "System Manager" in roles:
        return False
    return "Installation Manager" in roles


# Paths an Installations supervisor may open — the Installations
# section ONLY. Everything else redirects to the Schedule. The
# supervisor needs the Installations www pages (schedule, treasury,
# reports, warehouse, workflow), every Installations Desk doctype
# (app/installation-*), the Installations Dashboard and its reports,
# and the Installations workspace. Any other module (Sales, Buying,
# Stock, Accounts, HR, ...) or /app/user is NOT allowed.
_SUPERVISOR_ALLOWED_PATHS = (
    "desk/installations",
    "desk/installation-work-order",
    "desk/installations/installation-work-order",
    "app/installations",
    "app/installation-work-order",
    "app/dashboard-view/Installations",
)
_SUPERVISOR_ALLOWED_PREFIXES = (
    "installations/",
    "app/installation-",
    "app/installations/",
    "app/dashboard-view/Installations/",
    "app/query-report/",
    "app/report/",
    "desk/installations/",
    "desk/installation-work-order/",
    # Studio `fsm` app (2026-12-10): same reason as the technician
    # list above — the supervisor must also be able to open the
    # published Studio Work Order page and reports directly.
    "fsm/",
    "dev/fsm/",
    "api/",
    "assets/",
    "files/",
    "private/files/",
)


def _is_allowed_supervisor_path(path):
    """True when an Installations supervisor may open this (stripped) path.

    NOTE: the root ("" / "index") is deliberately NOT allowed — a
    supervisor hitting the root is redirected to the Schedule (their
    home), not shown the blank Desktop.
    """
    p = path.strip("/ ")
    if p in ("login", "logout", "api"):
        return True
    if p in _SUPERVISOR_ALLOWED_PATHS:
        return True
    return p.startswith(_SUPERVISOR_ALLOWED_PREFIXES)


# Desk Work Order FORM routes (detail URL with a name). The list URL is
# the same path WITHOUT a trailing name segment.
_DESK_WO_FORM_PREFIXES = (
    "app/installation-work-order/",
    "desk/installations/installation-work-order/",
    "desk/installation-work-order/",
)


def _desk_work_order_form_name(path):
    """Work Order name when `path` is a Desk Work Order FORM URL, else None.

    The Desk form is hidden (2026-12-10, Osama approved): everyone opens
    Work Orders in the published Studio page instead. Only a DETAIL url
    (a name after the list path) counts — the list url itself (no name)
    stays accessible, and Studio urls (fsm/..., dev/fsm/...) never match
    because they do not start with a Desk prefix. The remainder must be
    a single segment (a Work Order name); deeper paths are not a form
    url. "new" also matches: /app/installation-work-order/new redirects
    to the Studio new-order page, which handles it.
    """
    from urllib.parse import quote, unquote

    p = (path or "").strip("/ ")
    for prefix in _DESK_WO_FORM_PREFIXES:
        if p.startswith(prefix):
            name = unquote(p[len(prefix):].strip("/"))
            if name and "/" not in name:
                return quote(name, safe="")
    return None


def technician_desk_guard():
    """Server-side guard for Desk routes, run as a `before_request` hook.

    The `website_path_resolver` hook only intercepts website (www)
    pages — Desk routes (/app/..., /desk...) bypass it, so a direct
    URL such as /app/user opened the Users page for a technician.
    This hook catches every request: when a pure technician/driver
    loads a Desk page that is not the Work Order list/form, redirect
    them back to the Work Order list. API calls (/api/...), static
    assets, login/logout and the Work Order routes themselves are
    never redirected, so legitimate backend requests keep working.

    The Desk Work Order FORM itself is hidden (2026-12-10, Osama
    approved): a detail url (/app/installation-work-order/<name> or
    /desk/.../installation-work-order/<name>) redirects EVERY role to
    the published Studio page (/fsm/work-order/<name>). The list url
    (no name) is NOT redirected.

    MUST raise a werkzeug HTTPException, NOT frappe.redirect():
    frappe.redirect() raises frappe.exceptions.Redirect, a plain
    Exception, which the app's except-block sends to
    handle_exception() and renders as a "301: uncaught exception"
    error page. And werkzeug.exceptions.Found does NOT exist in this
    Werkzeug version (removed; only the redirect() helper remains),
    so importing it raises ImportError and breaks EVERY Desk page
    with a 500. The fix is a tiny local HTTPException subclass whose
    get_response() returns a 302 redirect Response — the app's
    except-block calls get_response() on any HTTPException, so the
    browser gets a proper redirect instead of an error page.
    """
    user = frappe.session.user
    if user == "Guest":
        return
    # Only page loads to Desk routes; never touch API/asset requests.
    req_path = (frappe.request.path or "").strip("/")
    if not req_path.startswith(("app/", "desk")):
        return
    # Desk Work Order form -> published Studio page (2026-12-10, Osama
    # approved): the Desk form is hidden, not deleted, so this is
    # reversible. Applies to ALL roles (technician, supervisor,
    # Administrator) and runs before the role-based lockdown below.
    # Only the DETAIL url (with a Work Order name) redirects; the list
    # url (no name) stays accessible — it is the "All Work Orders"
    # destination. Studio urls never reach here (they do not start
    # with app/ or desk/), so the allow-list fix is untouched.
    wo_name = _desk_work_order_form_name(req_path)
    if wo_name:
        raise _DeskRedirect("/fsm/work-order/" + wo_name)
    if _is_pure_technician(user):
        # Own User form is allowed (language / password change).
        if _is_own_user_form(req_path, user):
            return
        if not _is_allowed_tech_path(req_path):
            raise _DeskRedirect("/app/installation-work-order")
    elif _is_installations_supervisor(user):
        # Own User form is allowed (language / password change).
        if _is_own_user_form(req_path, user):
            return
        if not _is_allowed_supervisor_path(req_path):
            raise _DeskRedirect("/desk/installations")


class _DeskRedirect(HTTPException):
    """302 redirect usable from a before_request hook.

    A minimal werkzeug HTTPException: the app's except-block calls
    get_response() on it and returns the redirect Response. Only
    used by technician_desk_guard().
    """

    code = 302

    def __init__(self, location):
        super().__init__()
        self.location = location

    def get_response(self, environ=None):
        from werkzeug.wrappers import Response

        return Response("", status=self.code, headers={"Location": self.location})


def root_home_redirect(path):
    """Redirect the site root to the signed-in user's home page.

    A `get_website_user_home_page` hook alone is not enough for the
    root URL: the website router renders the Desk template for a
    home_page starting with 'desk/', but the Desk app then shows its
    default empty Desktop for the '/' URL instead of the home page.
    A real redirect (changing the browser URL) is needed so the Desk
    opens at the home page for a pure technician or supervisor (or
    /desk for everyone else). Only the root is intercepted; every
    other path is resolved normally. Registered as a
    `website_path_resolver` hook.

    Technician/driver lockdown (2026-11-30): a pure technician or
    driver may open ONLY the Work Order list/form. Any other Desk or
    website page (including /desk itself, /app/<other doctype>, the
    schedule/map/treasury pages) redirects back to the Studio Work
    Order list (their home, 2026-12-10). API calls, static assets
    and login/logout are never redirected, so legitimate backend
    requests keep working.
    """
    from frappe.website.path_resolver import resolve_path
    from frappe.website.utils import get_home_page

    user = frappe.session.user
    if user != "Guest" and _is_pure_technician(user):
        if not _is_allowed_tech_path(path):
            frappe.redirect("/fsm/work-orders")
        return resolve_path(path)

    # Installations supervisor: Installations section only. Any other
    # page (another module, /desk itself, /app/<other doctype>)
    # redirects to the Work Orders section of the Installations Desk
    # shell, their home (2026-12-12) — the real Desk sidebar stays
    # visible and Studio loads once inside the shell.
    if user != "Guest" and _is_installations_supervisor(user):
        if not _is_allowed_supervisor_path(path):
            frappe.redirect("/desk/installations/installation-studio/work-orders")
        return resolve_path(path)

    if path.strip("/ ") in ("", "index") and user != "Guest":
        home = get_home_page()
        if home and home.strip("/") not in ("", "index"):
            frappe.redirect("/" + home.strip("/"))
    return resolve_path(path)


def technician_home_page(user):
    """Home page for a pure installation technician and the supervisor.
    The technician lands on the published Studio Work Order list
    (full-screen, lockdown unchanged); the supervisor lands on the
    Work Orders section of the Installations Desk shell so the real
    Desk sidebar is present. Returns None for everyone
    else (managers, the Administrator, accounts) so they fall back to
    the normal home page.

    This is a `get_website_user_home_page` hook, used instead of the
    Role's `home_page` field, because the Administrator holds ALL roles
    including Installation Technician — a Role home_page would redirect
    the Administrator to the technician's list too. The technician
    URL is the published Studio list page (/fsm/work-orders,
    2026-12-10, Osama approved); the supervisor URL is the Desk shell
    Work Orders route (2026-12-12). The allow-lists in
    _is_allowed_tech_path / _is_allowed_supervisor_path already permit
    both, so the website_path_resolver does not redirect away from
    them. The Desk
    Work Order list is NOT the home any more (the Desk form is hidden
    and the Studio list is the landing page for field staff).
    """
    if user == "Administrator":
        return None
    roles = set(frappe.get_roles(user))
    if "Installation Technician" in roles and not _is_manager(user):
        return "/fsm/work-orders"
    if "Installation Manager" in roles and "System Manager" not in roles:
        return "/desk/installations/installation-studio/work-orders"
    return None


def dashboard_query(user=None):
    """Row-level scoping for Dashboard: a pure technician sees no dashboards.

    `get_list("Dashboard")` (used by the Desk sidebar to build the
    Dashboard link) does not call the `has_permission` hook per row, so
    this query condition is what actually hides the link. Everyone else
    gets no restriction.
    """
    user = user or frappe.session.user
    roles = set(frappe.get_roles(user))
    if "Installation Technician" in roles and not _is_manager(user):
        return "1 = 0"
    return ""


def dashboard_permission(doc, user=None, permission_type=None, **kwargs):
    """Block the Dashboard for a pure installation technician.

    The Dashboard DocType is readable by every Desk User, so the
    sidebar Dashboard link shows for the technician even though the
    Installations workspace is hidden from them. Denying it here hides
    the link and blocks /app/dashboard for them. Everyone else is
    allowed (return True): Frappe's has_controller_permissions treats
    a falsy return — including None — as a denial, so "no opinion"
    must be True, not None. Returning None here wrongly blocked the
    Dashboard for every non-technician too (e.g. the supervisor).
    """
    user = user or frappe.session.user
    roles = set(frappe.get_roles(user))
    if "Installation Technician" in roles and not _is_manager(user):
        return False
    return True


def order_permission(doc, user=None, permission_type=None, **kwargs):
    allowed = get_allowed_work_order_names(user)
    return allowed is None or doc.name in allowed


def receipt_query(user=None):
    """Row-level scoping for Installation Field Receipt, mirroring the
    Work Order scoping: managers see all; Accounts see receipts of Work
    Orders in their company scope; team members and area responsibles
    see receipts of the Work Orders they may see."""
    user = user or frappe.session.user
    if _is_manager(user):
        return ""

    if _finance(user):
        companies = _company_scope(user)
        if not companies:
            return "1 = 0"
        company_list = ", ".join(frappe.db.escape(company) for company in companies)
        return (
            "`tabInstallation Field Receipt`.`work_order` in ("
            "select `name` from `tabInstallation Work Order` "
            f"where `installation_company` in ({company_list}))"
        )
    allowed = get_allowed_work_order_names(user)
    if allowed is None:
        return ""
    if not allowed:
        return "1 = 0"
    names = ", ".join(frappe.db.escape(name) for name in allowed)
    return "`tabInstallation Field Receipt`.`work_order` in (" + names + ")"


def receipt_permission(doc, user=None, permission_type=None, **kwargs):
    """Document-level permission for Installation Field Receipt.

    Same scoping as receipt_query, plus a technician may always see a
    receipt they created themselves (mirrors the DocType's if_owner).
    """
    user = user or frappe.session.user
    if _is_manager(user):
        return True

    if _finance(user):
        company = frappe.db.get_value(
            "Installation Work Order", doc.work_order, "installation_company"
        )
        return company in _company_scope(user)
    allowed = get_allowed_work_order_names(user)
    return (allowed is not None and doc.work_order in allowed) or doc.owner == user
