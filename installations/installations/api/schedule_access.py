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

	areas = _areas_for_user(user)
	if areas:
		area_orders = frappe.get_all(
			"Installation Work Order",
			filters={"service_area": ["in", areas], "docstatus": ["!=", 2]},
			pluck="name",
		)
		allowed.update(area_orders)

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
        }, fields=["parent","technician","technician_name","driver","driver_name","assistant","assistant_name"], order_by="idx asc")
        assignments = {}
        for row in team:
            for field, role in (("technician", "Technician"), ("driver", "Driver"), ("assistant", "Assistant")):
                if not row.get(field):
                    continue
                assignments.setdefault(row.parent, []).append(
                    {"id": row[field], "name": row.get(field + "_name") or row[field], "role": role}
                )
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


def receipt_query(user=None):
    """Row-level scoping for Installation Field Receipt, mirroring the
    Work Order scoping: managers see all; Accounts see receipts of Work
    Orders in their company scope; team members and area responsibles
    see receipts of the Work Orders they may see."""
    user = user or frappe.session.user
    if _is_manager(user):
        return ""
    from installations.installations.api.expense_requests import company_scope, finance

    if finance(user):
        companies = company_scope(user)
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
    from installations.installations.api.expense_requests import company_scope, finance

    if finance(user):
        company = frappe.db.get_value(
            "Installation Work Order", doc.work_order, "installation_company"
        )
        return company in company_scope(user)
    allowed = get_allowed_work_order_names(user)
    return (allowed is not None and doc.work_order in allowed) or doc.owner == user
