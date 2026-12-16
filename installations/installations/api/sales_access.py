# Sales Order / Quotation seller + branch auto-fill and role-based
# scoping (Osama, 2026-12-02).
#
# Rules attach to ROLES, not people: a branch manager sees only his
# branch's orders (his Sales Person subtree); a seller sees only his
# own orders. When a manager/user logs in, a new Sales Order /
# Quotation shows HIS name + branch automatically and he cannot change
# them — the client script fills them and locks the fields, and the
# server validate below enforces it (a manager editing a seller's
# order never steals its seller).

import frappe

from installations.installations.api.customer_mobile import _get_customer_mobiles
from installations.installations.setup import config as installations_config

# Standard ERPNext roles see all sales documents by default. A site may
# map its own role names in site config; Installations does not depend on
# any role-mapping app.


def _sales_person_for_user(user):
	"""Sales Person linked to the user via Employee, or None."""
	employees = frappe.get_all("Employee", filters={"user_id": user}, pluck="name")
	if not employees:
		return None
	return frappe.db.get_value("Sales Person", {"employee": ["in", employees]}, "name")


def _subtree_sales_persons(node):
	"""The node plus all its descendants (nested set lft/rgt), self included."""
	row = frappe.db.get_value("Sales Person", node, ["lft", "rgt"], as_dict=True)
	if not row or not row.lft or not row.rgt:
		return [node]
	return frappe.get_all(
		"Sales Person",
		filters={"lft": ["between", [row.lft, row.rgt]]},
		pluck="name",
	)


@frappe.whitelist()
def get_my_sales_identity():
	"""{"sales_person": ..., "branch": ...} for the signed-in user, or {}.

	Used by the Sales Order / Quotation client scripts to auto-fill the
	seller + branch. Administrator / Guest and users with no
	Employee -> Sales Person link get {} (the fields stay editable
	for them).
	"""
	user = frappe.session.user
	if user in (None, "Guest", "Administrator"):
		return {}
	employee = frappe.db.get_value(
		"Employee", {"user_id": user}, ["name", "branch"], as_dict=True
	)
	if not employee:
		return {}
	sales_person = frappe.db.get_value("Sales Person", {"employee": employee.name}, "name")
	if not sales_person:
		return {}
	return {"sales_person": sales_person, "branch": employee.branch}


def get_allowed_sales_persons(user=None):
	"""Sales Person names the user may see sales orders for.

	Returns None = unrestricted (sees all), [] = sees nothing, or a
	list of Sales Person names. Branch manager -> his whole subtree;
	seller -> his own node only.
	"""
	user = user or frappe.session.user
	if user == "Administrator":
		return None
	if user in (None, "Guest"):
		return []
	roles = set(frappe.get_roles(user))
	# Pure field staff never open sales documents, even if an admin also
	# gave the login a sales role or a Sales Person identity.
	if "Installation Technician" in roles and not roles & {
		"Installation Manager", "System Manager"
	}:
		return []
	if roles & installations_config.sales_privileged_roles():
		return None
	node = _sales_person_for_user(user)
	if not node:
		return []
	if roles & installations_config.sales_manager_roles():
		return _subtree_sales_persons(node)
	if roles & installations_config.sales_user_roles():
		return [node]
	return []


def _names_in(allowed):
	return ", ".join(frappe.db.escape(name) for name in allowed)


def _team_condition(doctype, allowed):
	"""EXISTS over the Sales Team child table of the doctype."""
	return (
		"EXISTS (SELECT 1 FROM `tabSales Team` st "
		f"WHERE st.parenttype = {frappe.db.escape(doctype)} "
		"AND st.parentfield = 'sales_team' "
		f"AND st.parent = `tab{doctype}`.`name` "
		f"AND st.sales_person IN ({_names_in(allowed)}))"
	)


def sales_order_query(user=None):
	user = user or frappe.session.user
	allowed = get_allowed_sales_persons(user)
	if allowed is None:
		return ""
	if not allowed:
		if "Custom Sales User" in frappe.get_roles(user):
			return "`tabSales Order`.`owner` = " + frappe.db.escape(user)
		return "1 = 0"
	return _team_condition("Sales Order", allowed)


def quotation_query(user=None):
	"""Quotation has NO sales_team child table: scope by custom_seller."""
	allowed = get_allowed_sales_persons(user)
	if allowed is None:
		return ""
	if not allowed:
		return "1 = 0"
	return f"`tabQuotation`.`custom_seller` IN ({_names_in(allowed)})"


def sales_invoice_query(user=None):
	allowed = get_allowed_sales_persons(user)
	if allowed is None:
		return ""
	if not allowed:
		return "1 = 0"
	return _team_condition("Sales Invoice", allowed)


def delivery_note_query(user=None):
	allowed = get_allowed_sales_persons(user)
	if allowed is None:
		return ""
	if not allowed:
		return "1 = 0"
	return _team_condition("Delivery Note", allowed)


def _doc_sales_persons(doc, doctype):
	"""Sales Person names attached to the doc.

	Team rows (from the DB when the doc is saved, plus the in-memory
	rows of a new/edited doc) and custom_seller when the doctype has
	it. custom_seller matters on a NEW Sales Order: the permission
	check in insert() runs BEFORE validate() adds the team row, so
	without it a seller could not save his own new order.
	"""
	persons = set()
	if doc.get("name"):
		persons.update(
			frappe.get_all(
				"Sales Team",
				filters={
					"parenttype": doctype,
					"parent": doc.name,
					"parentfield": "sales_team",
				},
				pluck="sales_person",
			)
		)
	for row in doc.get("sales_team") or []:
		if row.get("sales_person"):
			persons.add(row.sales_person)
	if doc.get("custom_seller"):
		persons.add(doc.custom_seller)
	return persons


def _doc_permission(doc, doctype, user=None, ptype=None, permission_type=None):
	user = user or frappe.session.user
	if doctype == "Sales Order" and "Custom Sales User" in frappe.get_roles(user):
		ptype = ptype or permission_type
		if doc.owner == user or (doc.is_new() and ptype == "create"):
			return True
	allowed = get_allowed_sales_persons(user)
	if allowed is None:
		return True
	persons = _doc_sales_persons(doc, doctype)
	if not persons:
		# A doc with no sales person at all stays invisible to
		# restricted users — EXCEPT a brand-new doc being created by
		# a sales user: insert() checks permission BEFORE validate()
		# stamps the seller, and the stamp guarantees the order
		# becomes the creator's own, so there is nothing to leak.
		# NOTE: Frappe calls this hook with ptype=, not
		# permission_type= (verified in frappe/permissions.py).
		ptype = ptype or permission_type
		return (
			bool(doc.is_new())
			and ptype == "create"
			and _sales_person_for_user(user or frappe.session.user) is not None
		)
	return bool(persons & set(allowed))


def sales_order_permission(doc, user=None, ptype=None, permission_type=None, **kwargs):
	return _doc_permission(doc, "Sales Order", user, ptype, permission_type)


def quotation_permission(doc, user=None, ptype=None, permission_type=None, **kwargs):
	return _doc_permission(doc, "Quotation", user, ptype, permission_type)


def sales_invoice_permission(doc, user=None, ptype=None, permission_type=None, **kwargs):
	return _doc_permission(doc, "Sales Invoice", user, ptype, permission_type)


def delivery_note_permission(doc, user=None, ptype=None, permission_type=None, **kwargs):
	return _doc_permission(doc, "Delivery Note", user, ptype, permission_type)


def _fill_customer_mobiles(doc):
	"""Carry the Customer's mobiles onto a Sales Order / Quotation.

	Server-side safety net for the client script: when the mobiles are
	empty, fill them from the Customer (Mobile 1 / Mobile 2, falling
	back to the legacy mobile). Also fills contact_mobile and links the
	Customer's primary contact when missing. Runs on every validate
	(new and existing docs), never overwriting a value already set.
	"""
	customer = None
	if doc.doctype == "Sales Order":
		customer = doc.get("customer")
	elif doc.doctype == "Quotation" and doc.get("party_type") == "Customer":
		customer = doc.get("party_name")
	if not customer:
		return
	m1, m2 = _get_customer_mobiles(customer)
	if doc.doctype == "Sales Order":
		# One visible read-only Customer Mobile directly above Location:
		# Mobile 1, falling back to Mobile 2. Always re-sync from the
		# Customer so changing the customer updates the number; Mobile 2
		# stays stored hidden for the Work Order's second phone.
		doc.custom_customer_mobile = m1 or m2
		doc.custom_customer_mobile_2 = m2
	else:
		if not doc.get("custom_customer_mobile") and m1:
			doc.custom_customer_mobile = m1
		if not doc.get("custom_customer_mobile_2") and m2:
			doc.custom_customer_mobile_2 = m2
	if not doc.get("contact_mobile") and m1:
		doc.contact_mobile = m1
	if not doc.get("contact_person"):
		primary = frappe.db.get_value(
			"Customer", customer, "customer_primary_contact"
		)
		if primary:
			doc.contact_person = primary


def enforce_seller_branch(doc, method=None):
	"""Auto-fill seller + branch on a NEW Sales Order / Quotation from
	the logged-in user, and add the seller to the Sales Team (SO only).

	Existing docs are never touched: a manager editing a seller's
	order must not steal its seller. Users with no sales identity
	(Admin / GM / Accountant) may set the fields manually.
	"""
	# The Customer's mobiles travel onto the order (new and existing
	# docs) — this part is not restricted to new docs.
	_fill_customer_mobiles(doc)
	if not doc.is_new():
		return
	identity = get_my_sales_identity()
	if not identity.get("sales_person"):
		return
	doc.custom_seller = identity["sales_person"]
	if identity.get("branch"):
		doc.custom_branch = identity["branch"]
	if doc.doctype == "Sales Order" and not doc.get("sales_team"):
		doc.append(
			"sales_team",
			{"sales_person": identity["sales_person"], "allocated_percentage": 100},
		)
