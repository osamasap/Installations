import frappe
from frappe import _
from frappe.model.document import Document


# The team table is one row per crew: each row has three columns, one
# Technician, one Driver and one Assistant. A Work Order can have several
# rows, so it can carry more than one Technician, Driver or Assistant
# when the job needs it. Any one person on any row is enough; the others
# are optional. These helpers read the team back in the old per-person
# shape so the rest of the app (collection, schedule, reports, costing,
# ...) does not have to know about the columns.
TEAM_COLUMNS = (
	("technician", "Technician"),
	("driver", "Driver"),
	("assistant", "Assistant"),
)


def team_assignments(work):
	"""The crew of a Work Order as [{employee, employee_name, role}]."""
	assignments = []
	for row in work.get("team") or []:
		for field, role in TEAM_COLUMNS:
			employee = row.get(field)
			if not employee:
				continue
			assignments.append(
				frappe._dict(
					employee=employee,
					employee_name=row.get(field + "_name") or employee,
					role=role,
				)
			)
	return assignments


def team_employee_ids(work):
	"""The set of Employee names assigned to a Work Order."""
	return {row.employee for row in team_assignments(work)}


def team_role_of(work, employee):
	"""The assignment role of an Employee on a Work Order, or None."""
	for row in team_assignments(work):
		if row.employee == employee:
			return row.role
	return None

class InstallationWorkOrder(Document):
	def validate(self):
		# Once a Work Order is Closed or Cancelled it is frozen: no field
		# may be changed. This guard runs first so a closed order cannot
		# be edited through the Desk, the technician page (save_work) or
		# any API. The act of closing/cancelling itself is not blocked:
		# when the status is being changed TO Closed/Cancelled, the
		# stored status is still the previous (open) one. The one
		# exception is a manager reopen: a manager may move a closed
		# order back to an open status so the field team can correct
		# it (e.g. the collections) — every other change to a closed
		# order stays blocked.
		previous = self.get_doc_before_save()
		if previous and previous.get("status") in ("Closed", "Cancelled"):
			reopening = self.status not in ("Closed", "Cancelled") and self.status != previous.get("status")
			is_manager = frappe.session.user == "Administrator" or bool(
				{"Installation Manager", "System Manager"} & set(frappe.get_roles())
			)
			if not (reopening and is_manager):
				frappe.throw(_("A closed or cancelled work order cannot be changed."))
		self.validate_start_work_permission(previous)
		self.validate_finish_work_permission(previous)
		self.validate_technician_field_lock(previous)
		self.validate_sales_order_unique(previous)
		# The invoice reference is plain text (see DocType): if the
		# linked draft was deleted, drop the stale name so a new draft
		# can be created again.
		if self.get("sales_invoice") and not frappe.db.exists(
			"Sales Invoice", self.sales_invoice
		):
			self.sales_invoice = None
		self.set_collection_target_from_sales_order()
		self.sync_service_item_from_services()
		self.validate_service_scope()
		from installations.installations.api.job_costing import set_order_costing

		set_order_costing(self)
		from installations.installations.api.visit_summary import update_service_prices, set_services_totals

		update_service_prices(self)
		set_services_totals(self)
		self.set_service_item_name()
		self.apply_technician_defaults()
		self.auto_schedule_end_time()
		self.validate_team_edit_permission()
		self.set_team_employee_names()
		self.validate_team()
		self.validate_work_approval()
		self.validate_execution_quantities()
		self.validate_collections()
		self.apply_location_link()
		if self.status in ("Closed", "Cancelled") and self.has_value_changed("status"):
			if self.status == "Closed":
				# Approval is required to close, whatever the job type:
				# the old check only applied when installation_job_type
				# was set, so an order with an empty job type could be
				# closed without any approval.
				if not self.get("work_approved"):
					frappe.throw(_("Approve the work before closing."))
				self.validate_close_requirements()
		if self.status == "Done - Pending Approval" and self.has_value_changed("status"):
			from installations.installations.api.collection_payments import (
				validate_finish_work_vouchers,
			)

			validate_finish_work_vouchers(self)
			# The technician must describe the work done (in the Work Done
			# field on this Work Order) before marking the order done.
			# apply_technician_defaults (above) already filled a ready
			# description and the executed quantities, so the technician
			# only edits them when the actual work differed.
			from frappe.utils import strip_html

			if not (strip_html(self.get("work_done") or "") or "").strip():
				frappe.throw(
					_("Describe the work done in the Work Done field before marking this work order Done - Pending Approval.")
				)

	def validate_sales_order_unique(self, previous=None):
		"""One Work Order per Sales Order, on every creation path.

		Checked on insert and when the Sales Order link changes, so a
		manual Work Order linked to an order that already has one is
		rejected at save, not only in the picker."""
		if not self.sales_order:
			return
		if not self.is_new() and previous and previous.get("sales_order") == self.sales_order:
			return
		existing = frappe.db.get_value(
			"Installation Work Order",
			{"sales_order": self.sales_order, "name": ["!=", self.name or ""]},
			"name",
		)
		if existing:
			frappe.throw(_("This Sales Order already has a work order."))

	def set_collection_target_from_sales_order(self):
		"""Fill the collection target when a Work Order is created from,
		or newly linked to, a Sales Order with no target set yet.

		Creation paths through api/sales_order already set the target;
		this covers a Work Order inserted or linked any other way. It
		runs only on insert or when the Sales Order link itself
		changes, so a manager's later edit (or deliberate unset) of
		the target is never overwritten.
		"""
		if not self.sales_order or self.get("collection_target_set"):
			return
		previous = self.get_doc_before_save()
		newly_linked = (
			self.is_new()
			or not previous
			or previous.get("sales_order") != self.sales_order
		)
		if not newly_linked:
			return
		from installations.installations.api.sales_order import (
			amount_to_collect_for,
		)

		so = frappe.db.get_value(
			"Sales Order",
			self.sales_order,
			["grand_total", "advance_paid"],
			as_dict=True,
		)
		if not so:
			return
		self.collection_target = amount_to_collect_for(so)
		self.collection_target_set = 1

	def onload(self):
		from installations.installations.api.visit_summary import collection_options, visit_summary

		self.set_onload("visit_summary", visit_summary(self))
		self.set_onload("collection_options", collection_options(self))

	def validate_start_work_permission(self, previous=None):
		"""Only the assigned technician or driver may start the work.

		Owner rule (2026-12-13): a manager or supervisor must not start
		a work order; only the technician or driver assigned on it
		(mapped designations) starts it. This guards the Open/Assigned
		-> In Progress transition on every save path (Desk button,
		workflow action, API, Flutter). Return Work and Reopen also
		land on In Progress but come from Done - Pending Approval /
		Closed, so the supervisor/manager keeps those.
		"""
		previous = previous or self.get_doc_before_save()
		if not previous:
			return
		if previous.get("status") not in ("Open", "Assigned"):
			return
		if self.status != "In Progress":
			return
		from installations.installations.api.employee_assignment import (
			employee_can_collect,
		)
		from installations.installations.api.schedule_access import employees_for_user

		starters = {
			row.employee
			for row in team_assignments(previous)
			if row.role in ("Technician", "Driver")
		}
		mine = set(employees_for_user(frappe.session.user)) & starters
		if not any(employee_can_collect(employee, self.company) for employee in mine):
			frappe.throw(
				_(
					"Only the assigned technician or driver can start this "
					"work order. A manager or supervisor cannot start work."
				),
				frappe.PermissionError,
			)

	def validate_finish_work_permission(self, previous=None):
		"""Only the assigned technician or driver may finish the work.

		Owner rule (2026-12-13): opening and finishing a work order
		are the technician's/driver's responsibility only; a manager
		or supervisor must not finish it (and does not even see the
		action). This guards the In Progress -> Done - Pending
		Approval transition on every save path (Desk button, workflow
		action, API, Flutter). Collection vouchers still post at
		Finish exactly as before, when the technician/driver finishes.
		"""
		previous = previous or self.get_doc_before_save()
		if not previous:
			return
		if previous.get("status") != "In Progress":
			return
		if self.status != "Done - Pending Approval":
			return
		from installations.installations.api.employee_assignment import (
			employee_can_collect,
		)
		from installations.installations.api.schedule_access import employees_for_user

		finishers = {
			row.employee
			for row in team_assignments(previous)
			if row.role in ("Technician", "Driver")
		}
		mine = set(employees_for_user(frappe.session.user)) & finishers
		if not any(employee_can_collect(employee, self.company) for employee in mine):
			frappe.throw(
				_(
					"Only the assigned technician or driver can finish this "
					"work order. A manager or supervisor cannot finish work."
				),
				frappe.PermissionError,
			)

	def validate_technician_field_lock(self, previous=None):
		"""Pure technicians/drivers are read-only except their actions.

		They may start/finish (guarded separately), record collections
		(guarded separately), and write the Technician's Work report,
		notes, photos, execution date and execution quantities. Every
		other field and child table is supervisor data and cannot be
		changed through the form, REST or Flutter.
		"""
		previous = previous or self.get_doc_before_save()
		if not previous:
			return
		roles = set(frappe.get_roles())
		if (
			"Installation Technician" not in roles
			or roles & {"Installation Manager", "System Manager"}
			or frappe.session.user == "Administrator"
		):
			return

		def norm(value):
			if value in (None, ""):
				return ""
			if isinstance(value, float) and value.is_integer():
				return str(int(value))
			return str(value).strip()

		if self.status != previous.get("status"):
			starting = (
				previous.get("status") in ("Open", "Assigned")
				and self.status == "In Progress"
			)
			finishing = (
				previous.get("status") == "In Progress"
				and self.status == "Done - Pending Approval"
			)
			if not (starting or finishing):
				frappe.throw(
					_("Technicians and drivers can only open their assigned work orders."),
					frappe.PermissionError,
				)

		allowed = {
			"status", "work_done", "technician_notes", "photos",
			"execution_date",
			# Derived/server-maintained values, never typed by field staff.
			"services_total", "manual_services_total", "service_item_name",
			"collection_target", "collection_target_set",
		}
		ignored = {
			"name", "owner", "creation", "modified", "modified_by",
			"docstatus", "idx", "naming_series", "_user_tags", "_comments",
			"_assign", "_liked_by", "team", "sales_items",
			"bundle_components", "additional_services",
			"execution_quantities", "collections", "services_what_to_do",
			"visit_summary",
		}
		for field in self.meta.fields:
			fieldname = field.fieldname
			if fieldname in allowed or fieldname in ignored:
				continue
			if field.fieldtype in ("Tab Break", "Section Break", "Column Break", "HTML"):
				continue
			if norm(self.get(fieldname)) != norm(previous.get(fieldname)):
				frappe.throw(
					_("Technicians and drivers can only open their assigned work orders."),
					frappe.PermissionError,
				)

		def child_signature(doc, table, fields):
			return [
				tuple(norm(row.get(field)) for field in fields)
				for row in doc.get(table) or []
			]

		locked_tables = {
			"team": ("technician", "driver", "assistant", "notes"),
			"sales_items": (
				"item_code", "item_name", "description", "qty", "uom",
				"warehouse", "sales_order_item",
			),
			"bundle_components": (
				"bundle_item", "item_code", "qty", "uom", "sales_order_item",
			),
			"additional_services": (
				"service_item", "source", "qty", "customer_approved",
				"approval_reference", "unit_rate", "line_amount",
				"manual_price", "currency", "notes",
			),
		}
		for table, fields in locked_tables.items():
			if child_signature(self, table, fields) != child_signature(previous, table, fields):
				frappe.throw(
					_("Technicians and drivers can only open their assigned work orders."),
					frappe.PermissionError,
				)

		# Execution quantities: quantity only. Employee, role and
		# compensation are supervisor data.
		old_execution = {
			row.name: row for row in previous.get("execution_quantities") or []
		}
		for row in self.get("execution_quantities") or []:
			old = old_execution.get(row.name)
			if old and (
				row.employee != old.employee
				or norm(row.commission_rate) != norm(old.commission_rate)
			):
				frappe.throw(
					_("Technicians and drivers can only open their assigned work orders."),
					frappe.PermissionError,
				)

	def validate_collections(self):
		"""Validate direct Employee collections.

		The collector must be an active technician/driver Employee assigned
		to this order. A new or changed collector must be the logged-in
		Employee, so nobody records cash in another person's name. A row
		with a submitted voucher is locked. Managers and Accounts cannot
		change collections.

		Collections may only be added, changed or deleted while the
		order is In Progress both before and after the save (owner rule,
		2026-12-13): money cannot be received before Start Work or
		after Finish Work. Requiring the previous status too means the
		Start/Finish/Return/Reopen transition save itself cannot smuggle
		a collection change in; unchanged rows never block a transition
		or a later approval/close save.
		"""
		from frappe.utils import flt

		from installations.installations.api.employee_assignment import employee_can_collect
		from installations.installations.api.schedule_access import employees_for_user

		collectors = {
			row.employee
			for row in team_assignments(self)
			if row.role in ("Technician", "Driver")
		}
		my_employees = set(employees_for_user(frappe.session.user))
		previous = self.get_doc_before_save()
		old_rows = {}
		if previous:
			for row in previous.get("collections") or []:
				old_rows[row.name] = row
		current_rows = self.get("collections") or []
		current_by_name = {row.name: row for row in current_rows}
		collections_changed = set(old_rows) != set(current_by_name) or any(
			flt(old_rows[row.name].amount) != flt(row.amount)
			or old_rows[row.name].collector != row.collector
			or old_rows[row.name].mode_of_payment != row.mode_of_payment
			or old_rows[row.name].payment_entry != row.payment_entry
			or old_rows[row.name].journal_entry != row.journal_entry
			for row in current_rows
			if row.name in old_rows
		)
		# Same-type collections aggregate on one row (Osama, 2026-12-14):
		# rows with the same collector and mode of payment merge into
		# the first row, so Finish Work makes ONE voucher for the
		# total. Merging runs only inside the collection window: a
		# save that itself changes the collections while In Progress
		# (grid entry), or the Finish transition. A manager save that
		# does not touch collections never merges (and never blocks),
		# and rows with a submitted voucher are locked historical
		# rows — never merged into or away.
		merge_window = previous and previous.get("status") == "In Progress" and (
			(self.status == "In Progress" and collections_changed)
			or self.status == "Done - Pending Approval"
		)
		if merge_window:
			def _submitted_voucher(row):
				if row.journal_entry and frappe.db.get_value(
					"Journal Entry", row.journal_entry, "docstatus"
				) == 1:
					return True
				if row.payment_entry and frappe.db.get_value(
					"Payment Entry", row.payment_entry, "docstatus"
				) == 1:
					return True
				return False

			groups = {}
			for row in self.get("collections") or []:
				if not row.collector or not row.mode_of_payment:
					continue
				if _submitted_voucher(row):
					continue
				groups.setdefault((row.collector, row.mode_of_payment), []).append(row)
			merged_events = []
			merged_row_names = set()
			merged_targets = set()
			for rows in groups.values():
				if len(rows) < 2:
					continue
				target = rows[0]
				for row in rows[1:]:
					target.amount = flt(target.amount) + flt(row.amount)
					if row.name not in old_rows:
						# A row added in this save: its amount is a new
						# collection event for the activity log.
						merged_events.append({
							"collector": row.collector,
							"amount": flt(row.amount),
							"mode_of_payment": row.mode_of_payment,
							"row_name": target.name,
						})
					merged_row_names.add(row.name)
					self.remove(row)
				merged_targets.add(target.name)
			if merged_row_names:
				self._merged_collection_events = merged_events
				self._merged_collection_row_names = merged_row_names
				self._merged_collection_targets = merged_targets
				current_rows = self.get("collections") or []
				current_by_name = {row.name: row for row in current_rows}
		if collections_changed and not (
			previous
			and previous.get("status") == "In Progress"
			and self.status == "In Progress"
		):
			frappe.throw(
				_(
					"Collections can only be recorded or changed while the "
					"work order is In Progress. Start the work first, and "
					"record collections before Finish Work."
				)
			)
		changed = False
		for row in self.get("collections") or []:
			if not row.collector and my_employees:
				mine = my_employees & collectors
				row.collector = next(iter(mine), None) if mine else next(iter(my_employees), None)
			if not row.collector or row.collector not in collectors:
				frappe.throw(_("Choose a technician or driver assigned to this work order."))
			if not employee_can_collect(row.collector, self.company):
				frappe.throw(_("Only an active technician or driver employee can collect."))
			if frappe.db.get_value("Employee", row.collector, "company") != self.company:
				frappe.throw(_("The collecting employee belongs to another company."))
			if flt(row.amount) <= 0:
				frappe.throw(_("Enter a positive collected amount."))
			mode = frappe.db.get_value(
				"Mode of Payment", row.mode_of_payment, ["enabled"], as_dict=True
			)
			if not mode or not mode.enabled:
				frappe.throw(_("Choose an enabled mode of payment."))
			old = old_rows.get(row.name)
			if old is None or old.collector != row.collector:
				if my_employees and row.collector not in my_employees:
					frappe.throw(_("A collection must be recorded in the name of the user who is logged in."))
			if (
				old is None
				or flt(old.amount) != flt(row.amount)
				or old.collector != row.collector
				or old.mode_of_payment != row.mode_of_payment
			):
				changed = True
				if old and old.mode_of_payment != row.mode_of_payment:
					frappe.throw(_("You cannot change the payment method after adding a collection. Only the amount can be edited."))
				if old and old.payment_entry:
					if frappe.db.get_value("Payment Entry", old.payment_entry, "docstatus") == 1:
						frappe.throw(_("This collection is already approved and cannot be changed."))
				if old and old.journal_entry:
					if frappe.db.get_value("Journal Entry", old.journal_entry, "docstatus") == 1:
						frappe.throw(_("This collection is already approved and cannot be changed."))
		current_names = {row.name for row in self.get("collections") or []}
		for name, old in old_rows.items():
			if name not in current_names:
				changed = True
				if old.payment_entry and frappe.db.get_value("Payment Entry", old.payment_entry, "docstatus") == 1:
					frappe.throw(_("This collection is already approved and cannot be changed."))
				if old.journal_entry and frappe.db.get_value("Journal Entry", old.journal_entry, "docstatus") == 1:
					frappe.throw(_("This collection is already approved and cannot be changed."))
		if changed and not (my_employees & collectors):
			frappe.throw(_("Only the assigned technician or driver can change the collections."))

	def validate_execution_quantities(self):
		"""Execution rows name an assigned Employee and snapshot the slot."""
		assigned = {row.employee: row.role for row in team_assignments(self)}
		seen = set()
		for row in self.get("execution_quantities") or []:
			if not row.employee or row.employee not in assigned:
				frappe.throw(_("Execution quantities must name an employee assigned to this work order."))
			if row.employee in seen:
				frappe.throw(_("Each employee can have only one execution quantity row."))
			seen.add(row.employee)
			row.role = assigned[row.employee]
			if int(row.qty or 0) <= 0:
				frappe.throw(_("Enter a positive execution quantity."))

	def on_update(self):
		self.sync_collection_payment_entries()
		self.create_finish_work_vouchers()
		# Before auto-assign: the team-add on an Open order is not a
		# reassignment yet (the assignment notification fires when the
		# order actually becomes Assigned, in the second on_update from
		# apply_workflow) — see notify_team_changes().
		self.notify_team_changes()
		self.notify_managers_on_finish()
		self.auto_assign_on_team_save()

	def notify_team_changes(self):
		"""Notify the crew when an order is assigned to them or
		reassigned (Osama, 2026-12-01): the notification panel above
		the cash card on the Work Order list shows it to the
		technician. A fresh assignment (status just became Assigned)
		notifies the whole crew; a team change on an already-assigned
		order notifies only the newly added members. Adding a team to
		an Open order notifies nobody yet — the assignment itself is
		the event."""
		previous = self.get_doc_before_save()
		prev_members = team_employee_ids(previous) if previous else set()
		prev_status = previous.get("status") if previous else None
		new_members = team_employee_ids(self)
		if self.status == "Assigned" and prev_status != "Assigned":
			targets = new_members
			subject = _("New work order assigned to you: {0}").format(self.name)
			title = _("New work order")
			event = "assigned"
		elif self.status != "Open" and (new_members - prev_members):
			targets = new_members - prev_members
			subject = _("Work order reassigned to you: {0}").format(self.name)
			title = _("Work order reassigned")
			event = "assigned"
		else:
			return
		if not targets:
			return
		from installations.installations.api.technician_notifications import (
			notify_employees,
		)

		notify_employees(targets, subject, self.name, exclude_user=frappe.session.user)
		# FCM push to the same crew (Osama, 2026-12-02): best-effort,
		# never blocks the notification or the save.
		try:
			from installations.installations.api.fcm_push import push_to_employees

			push_to_employees(
				targets,
				title,
				subject,
				{"work_order": self.name, "event": event},
				exclude_user=frappe.session.user,
			)
		except Exception:
			frappe.log_error("FCM push (assignment) failed", "FCM push")

	def notify_managers_on_finish(self):
		"""Notify the supervisor(s) when the work is finished (Osama,
		2026-12-02): the order becomes Done - Pending Approval and
		every user holding the Installation Manager role gets a
		Notification Log, so the Desk bell rings for them (with the
		sound hook). Fires once per transition — the previous status
		must not already be Done - Pending Approval. The technician
		is never notified of his own finish (and he holds no manager
		role anyway); a supervisor pressing Finish Work is excluded
		as the actor."""
		if self.status != "Done - Pending Approval":
			return
		previous = self.get_doc_before_save()
		if previous and previous.get("status") == "Done - Pending Approval":
			return
		managers = frappe.get_all(
			"Has Role",
			filters={"role": "Installation Manager", "parenttype": "User"},
			pluck="parent",
		)
		if not managers:
			return
		subject = _("Work finished on Installation Work Order {0} and is awaiting approval").format(
			self.name
		)
		from installations.installations.api.technician_notifications import (
			notify_users,
		)

		notify_users(
			managers,
			subject,
			self.name,
			exclude_user=frappe.session.user,
		)
		# FCM push to the same managers (Osama, 2026-12-02): a
		# manager with no Employee row or no token is skipped
		# silently; a failure never blocks the notification.
		try:
			from installations.installations.api.fcm_push import push_to_users

			push_to_users(
				managers,
				_("Work finished"),
				subject,
				{"work_order": self.name, "event": "finished"},
				exclude_user=frappe.session.user,
			)
		except Exception:
			frappe.log_error("FCM push (finish) failed", "FCM push")

	def auto_assign_on_team_save(self):
		"""Save assigns the order (Osama, 2026-12-01): the Assign button
		is gone, so when the supervisor saves an Open order that already
		has a team, the order moves to Assigned by itself. An Open order
		saved with no team stays Open. The workflow action enforces its
		own allowed roles (Installation Manager / System Manager); only
		they can save an Open order anyway (workflow allow_edit). The
		second save (from apply_workflow) re-runs on_update, but the
		status is then Assigned, so this does not fire again."""
		if self.status != "Open":
			return
		if not team_assignments(self):
			return
		from frappe.model.workflow import apply_workflow

		apply_workflow(self, "Assign")

	def create_finish_work_vouchers(self):
		"""Create collection vouchers on the Finish Work transition.

		Cash posts at once as a submitted Journal Entry; non-cash remains
		a draft Payment Entry for Accounts. Missing account/mode setup
		blocks the finish in validate() before this runs.
		"""
		if self.status != "Done - Pending Approval":
			return
		previous = self.get_doc_before_save()
		if previous and previous.get("status") == "Done - Pending Approval":
			return
		from installations.installations.api.collection_payments import (
			create_finish_work_vouchers as _create_finish_work_vouchers,
		)

		_create_finish_work_vouchers(self)

	def sync_collection_payment_entries(self):
		"""Keep the collections rows and their vouchers in step after
		the Work Order is saved. NO voucher is created here — the
		vouchers are made once, at Finish Work (Osama, 2026-11-30),
		so a row saved before the work is finished has no voucher
		yet. This only:
		- drops the draft voucher of a deleted row (a submitted one
		  is blocked by validate_collections, so it can never reach
		  here), and
		- rebuilds the draft voucher of a row that changed (amount,
		  collector or mode) — a Payment Entry or a custody Journal
		  Entry, whichever the row already has. A submitted voucher
		  is never rebuilt (validate_collections locks the row)."""
		from frappe.utils import flt

		from installations.installations.api.collection_payments import (
			rebuild_cash_custody_journal_entry,
			rebuild_collection_payment_entry,
		)

		previous = self.get_doc_before_save()
		old_rows = {}
		if previous:
			for row in previous.get("collections") or []:
				old_rows[row.name] = row
		current_names = {row.name for row in self.get("collections") or []}
		# Deleted rows: drop their draft voucher (a submitted one is
		# blocked by validate_collections, so it can never reach here).
		for name, old in old_rows.items():
			if name not in current_names:
				if old.payment_entry:
					pe_status = frappe.db.get_value("Payment Entry", old.payment_entry, "docstatus")
					if pe_status == 0:
						frappe.delete_doc("Payment Entry", old.payment_entry, ignore_permissions=True)
				if old.journal_entry:
					je_status = frappe.db.get_value("Journal Entry", old.journal_entry, "docstatus")
					if je_status == 0:
						frappe.delete_doc("Journal Entry", old.journal_entry, ignore_permissions=True)
		for row in self.get("collections") or []:
			old = old_rows.get(row.name)
			if not old:
				continue
			if flt(old.amount) == flt(row.amount) and old.collector == row.collector and old.mode_of_payment == row.mode_of_payment:
				continue
			if row.payment_entry:
				rebuild_collection_payment_entry(self, row)
			elif row.journal_entry:
				rebuild_cash_custody_journal_entry(self, row)

	def validate_close_requirements(self):
		"""Extra gates for closing (on top of approval).

		- A linked Sales Invoice (draft or submitted) must exist, unless
		  a manager explicitly ticked Close Without Invoice.
		- The money is NOT a close gate: approval/close is not linked
		  to Accounts submitting a non-cash draft or to cash being
		  deposited after Finish Work.
		"""
		from installations.installations.api.billing import (
			has_billable_service_items,
		)

		# No added billable service items: nothing to invoice, so
		# closing needs no invoice and no Close Without Invoice
		# tick (owner, 2026-12-15).
		if not has_billable_service_items(self):
			return
		if not self.get("close_without_invoice"):
			# A linked invoice draft is enough to close: the owner
			# creates the draft, then closes without being asked
			# about the invoice again; the draft stays a draft
			# for Accounts to submit later (owner, 2026-12-15).
			has_invoice = frappe.db.exists(
				"Sales Invoice",
				{
					"custom_installation_work_order": self.name,
					"docstatus": ["in", [0, 1]],
					"is_return": 0,
				},
			)
			if not has_invoice and self.get("sales_invoice"):
				has_invoice = frappe.db.get_value(
					"Sales Invoice", self.sales_invoice, "docstatus"
				) in (0, 1)
			if not has_invoice and self.get("sales_order"):
				has_invoice = frappe.db.exists(
					"Sales Invoice Item", {"sales_order": self.sales_order, "docstatus": 1}
				)
			if not has_invoice:
				frappe.throw(
					_(
						"Link a submitted Sales Invoice to this work order, "
						"or tick Close Without Invoice, before closing."
					)
				)

	def validate_service_scope(self):
		if self.sales_order:
			self.installation_job_type = "Sales Installation"
		elif self.installation_job_type == "Sales Installation":
			frappe.throw(_("Sales Installation requires a Sales Order."))
		elif self.installation_job_type in ("External Installation", "External Maintenance"):
			if not self.service_item or frappe.db.get_value("Item", self.service_item, "is_stock_item"):
				frappe.throw(_("Select a service item for external work."))

		for row in self.get("additional_services", []):
			if frappe.db.get_value("Item", row.service_item, "is_stock_item"):
				frappe.throw(_("Additional service row {0} requires a service item.").format(row.idx))
			if row.qty <= 0:
				frappe.throw(_("Enter a positive quantity in additional service row {0}.").format(row.idx))
			if row.customer_approved and not (row.approval_reference or "").strip():
				frappe.throw(_("Record customer approval for additional service row {0}.").format(row.idx))

	def sync_service_item_from_services(self):
		"""The single service item is hidden from the form (the Services
		table is the source of truth now, Osama 2026-12-01). Keep it in
		sync so billing and validation — which still read it — keep
		working. For a Sales Order order it is already set from the
		Sales Order; for an external order it comes from the first
		Services row, so the supervisor picks the service by adding a
		row instead of a separate field."""
		if self.get("service_item"):
			return
		rows = self.get("additional_services") or []
		if rows and rows[0].get("service_item"):
			self.service_item = rows[0].service_item

	def set_service_item_name(self):
		# Show the service item by its name, not its code. fetch_from covers
		# the form; this guarantees the stored value on every save (including
		# Work Orders created by the Sales Order trigger or manually).
		if self.get("service_item"):
			name = frappe.db.get_value("Item", self.service_item, "item_name")
			if name:
				self.service_item_name = name

	def auto_schedule_end_time(self):
		"""One AC takes 30 minutes (Osama, 2026-11-27): when the work
		start time is (re)written, set the end time to start + AC count
		x 30 minutes. It only recalculates when the start time changed
		in this save, so an end time the manager edited by hand stays
		as it is until the start time is written again."""
		if not self.get("scheduled_start_time"):
			return
		if not self.has_value_changed("scheduled_start_time"):
			return
		from installations.installations.api.visit_summary import installation_count_for

		count = int(installation_count_for(self) or 1)
		start = self.get("scheduled_start_time")
		# A Time field arrives as "HH:MM:SS", "HH:MM" or a timedelta.
		if hasattr(start, "total_seconds"):
			start_minutes = int(start.total_seconds() // 60)
		else:
			parts = str(start).split(":")
			start_minutes = int(parts[0]) * 60 + int(parts[1])
		end_minutes = (start_minutes + count * 30) % (24 * 60)
		self.scheduled_end_time = "{:02d}:{:02d}:00".format(
			end_minutes // 60, end_minutes % 60
		)

	def apply_technician_defaults(self):
		"""Fill the technician's fields with defaults so he only edits
		when something differs (Osama, 2026-11-27: approve-only).

		When the work has started (In Progress or Done - Pending
		Approval) and the fields are still empty:
		- work_done gets a ready description built from the installed
		  items (the bundle names) — the technician edits it only if
		  the actual work differed.
		- execution_quantities gets one row per technician on the team,
		  role Technician, qty = the planned installation count.
		"""
		if self.status not in ("In Progress", "Done - Pending Approval"):
			return
		from frappe.utils import flt, strip_html

		if not (strip_html(self.get("work_done") or "") or "").strip():
			bundle_items = {
				row.bundle_item for row in (self.get("bundle_components") or [])
			}
			names = [
				row.item_code
				for row in (self.get("sales_items") or [])
				if row.item_code in bundle_items
			]
			if names:
				self.work_done = _(
					"Installed {0} and verified proper operation."
				).format(", ".join(names))
			elif self.get("service_item_name"):
				self.work_done = _(
					"Completed {0} and verified proper operation."
				).format(self.service_item_name)
		if not self.get("execution_quantities"):
			count = self.get("installation_count_override")
			if not count:
				lines = self.get("sales_items", [])
				bundle_items = {
					row.bundle_item
					for row in (self.get("bundle_components") or [])
				}
				count = sum(
					flt(row.qty)
					for row in lines
					if row.item_code in bundle_items
				) or sum(
					flt(row.qty)
					for row in lines
					if self.service_item and row.item_code == self.service_item
				)
				if not count and self.installation_job_type == "External Installation":
					count = 1
			technicians = [
				row.technician
				for row in (self.get("team") or [])
				if row.technician
			]
			for employee in technicians:
				self.append(
					"execution_quantities",
					{
						"employee": employee,
						"role": "Technician",
						"qty": int(count or 1),
					},
				)

	def set_team_employee_names(self):
		# Show each assigned Employee by name, not by code.
		for row in self.get("team") or []:
			for field, _role in TEAM_COLUMNS:
				employee = row.get(field)
				if not employee:
					continue
				name = frappe.db.get_value("Employee", employee, "employee_name")
				if name:
					row.set(field + "_name", name)
		# Technician's Work and Collections show names, never codes, and
		# the name fields are plain text (not Employee links).
		for row in self.get("execution_quantities") or []:
			if row.employee:
				row.employee_name = frappe.db.get_value(
					"Employee", row.employee, "employee_name"
				) or row.employee_name
		for row in self.get("collections") or []:
			if row.collector:
				row.collector_name = frappe.db.get_value(
					"Employee", row.collector, "employee_name"
				) or row.collector_name

	def validate_team_edit_permission(self):
		from installations.installations.api.schedule_access import _is_manager

		previous = self.get_doc_before_save()

		def assignments(doc):
			if not doc:
				return []
			return [
				(row.get("technician"), row.get("driver"), row.get("assistant"))
				for row in doc.get("team", [])
			]

		if self.status in ("Done - Pending Approval", "Closed") and assignments(self) != assignments(previous):
			frappe.throw(_("The team cannot be changed after the work is finished."))
		if _is_manager(frappe.session.user):
			return
		if assignments(self) != assignments(previous):
			frappe.throw(_("Only installation supervisors can change the assigned team."), frappe.PermissionError)

	def validate_team(self):
		"""Validate Employee assignment by mapped designation and company."""
		from installations.installations.api.employee_assignment import (
			validate_assignment_employee,
		)

		rows = [
			row
			for row in (self.get("team") or [])
			if row.get("technician") or row.get("driver") or row.get("assistant")
		]
		self.set("team", rows)
		seen = {}
		for row in rows:
			for field, role in TEAM_COLUMNS:
				employee = row.get(field)
				if not employee:
					continue
				label = row.get(field + "_name") or employee
				if employee in seen:
					frappe.throw(
						_("Employee {0} is already on this work order's team. Each person can only be added once.").format(label),
						title=_("Duplicate employee"),
					)
				seen[employee] = role
				validate_assignment_employee(employee, field, self.company)
		if not rows and self.get("status") not in (None, "Open", "Cancelled"):
			frappe.throw(
				_("Assign an employee to the team before moving the work order forward."),
				title=_("Team required"),
			)

	def validate_work_approval(self):
		"""Only a supervisor may approve the work, and only once the
		work is described. The approval gates billing and closing."""
		from installations.installations.api.schedule_access import _is_manager

		previous = self.get_doc_before_save()
		prev_approved = bool(previous.get("work_approved")) if previous else False
		if bool(self.get("work_approved")) == prev_approved:
			return
		if not _is_manager(frappe.session.user):
			frappe.throw(
				_("Only installation supervisors can approve the work."),
				frappe.PermissionError,
			)
		if self.get("work_approved"):
			from frappe.utils import strip_html

			if not (strip_html(self.get("work_done") or "") or "").strip():
				frappe.throw(_("Describe the work done before approving the work."))

	def apply_location_link(self):
		"""Save a pasted Google Maps link / coordinates into the Location field.

		If Location link holds a Google Maps link or "lat, lng", parse it and
		store the coordinates in the Location (Geolocation) field. The link is
		applied when Location is empty or when the link changed since the last
		save, so a manually adjusted Location is not overwritten on re-save.
		An unparseable link only shows a warning and leaves Location unchanged.
		"""
		link = (self.get("location_link") or "").strip()
		if not link:
			return
		# Fast path: unchanged link with a stored location needs no
		# re-parse -- parsing a Google short link makes an HTTP
		# request and slowed every save by seconds.
		if self.get("location") and not self.is_new():
			stored_link = frappe.db.get_value(
				"Installation Work Order", self.name, "location_link"
			)
			if (stored_link or "").strip() == link:
				return
		try:
			from installations.installations.api.geocoding import (
				geolocation_geojson,
				parse_location_link,
			)
		except Exception:
			return
		coords = parse_location_link(link)
		if not coords:
			frappe.msgprint(
				_("Could not understand the pasted location link. Location was left unchanged."),
				indicator="orange",
			)
			return
		if self.get("location"):
			stored_link = None
			try:
				if not self.is_new():
					stored_link = frappe.db.get_value(
						"Installation Work Order", self.name, "location_link"
					)
			except Exception:
				stored_link = None
			if stored_link == link:
				return
		lat, lng = coords
		self.location = geolocation_geojson(lat, lng)
