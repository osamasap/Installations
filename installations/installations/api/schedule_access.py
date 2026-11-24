"""Who may see what on the Installations schedule page.

- A manager (Administrator, System Manager, or the Installation Manager
  role) sees every Installation Work Order.
- An installation team member (Technician, Driver or Assistant) sees only
  the Installation Work Orders where they are in the Work Order's team
  table (their Installation Team Member is linked to their Employee,
  which ties to their User).
- A user responsible for an Installation Service Area
  (Installation Service Area.responsible_user) sees only the Work Orders
  of that area.
- Anyone else sees nothing.
- Within the scope, open AND closed orders are both visible.
"""

import frappe


MANAGER_ROLES = ("System Manager", "Installation Manager")


def _is_manager(user):
	if user == "Administrator":
		return True
	return bool(set(frappe.get_roles(user)) & set(MANAGER_ROLES))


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


def _areas_for_user(user):
	"""Installation Service Areas this user is responsible for."""
	return frappe.get_all(
		"Installation Service Area", filters={"responsible_user": user}, pluck="name"
	)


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
		# Work Orders where this member is in the team table (any role).
		team_orders = frappe.get_all(
			"Installation Work Order Team",
			filters={"team_member": ["in", members], "parenttype": "Installation Work Order", "parentfield": "team"},
			pluck="parent",
		)
		allowed.update(team_orders)

	areas = _areas_for_user(user)
	if areas:
		area_orders = frappe.get_all(
			"Installation Work Order",
			filters={"service_area": ["in", areas], "docstatus": ["!=", 2]},
			pluck="name",
		)
		allowed.update(area_orders)

	return sorted(allowed)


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
    dates = date_conditions("scheduled_date", from_date, to_date)
    if len(dates) != 2:
        frappe.throw(frappe._("Select a calendar date range."))
    allowed = get_allowed_work_order_names()
    if allowed == []:
        return []
    filters = dates + [("status", "!=", "Cancelled")]
    if allowed is not None:
        filters.append(("name", "in", allowed))
    orders = frappe.get_all("Installation Work Order", filters=filters,
        fields=["name", "customer", "scheduled_date", "scheduled_start_time", "scheduled_end_time", "status"],
        order_by="scheduled_date asc, scheduled_start_time asc, name asc")
    if orders:
        team = frappe.get_all("Installation Work Order Team", filters={
            "parenttype":"Installation Work Order", "parentfield":"team",
            "parent":["in", [row.name for row in orders]],
        }, fields=["parent","team_member","member_name","role"], order_by="idx asc")
        assignments = {}
        for row in team:
            assignments.setdefault(row.parent, []).append({"id": row.team_member, "name": row.member_name, "role": row.role})
        for order in orders:
            order.team = assignments.get(order.name, [])
            for key in ("scheduled_start_time","scheduled_end_time"):
                if order[key] is not None:
                    hours, minutes, *_ = str(order[key]).split(":")
                    order[key] = f"{int(hours):02d}:{minutes}"
    return orders


def order_query(user=None):
    allowed = get_allowed_work_order_names(user)
    if allowed is None:
        return ""
    if not allowed:
        return "1 = 0"
    names = ", ".join(frappe.db.escape(name) for name in allowed)
    return "`tabInstallation Work Order`.`name` in (" + names + ")"


def order_permission(doc, user=None, permission_type=None, **kwargs):
    allowed = get_allowed_work_order_names(user)
    return allowed is None or doc.name in allowed


def report_query(user=None):
    allowed = get_allowed_work_order_names(user)
    if allowed is None:
        return ""
    if not allowed:
        return "1 = 0"
    names = ", ".join(frappe.db.escape(name) for name in allowed)
    return "`tabInstallation Report`.`work_order` in (" + names + ")"


def report_permission(doc, user=None, permission_type=None, **kwargs):
    allowed = get_allowed_work_order_names(user)
    return allowed is None or doc.work_order in allowed
