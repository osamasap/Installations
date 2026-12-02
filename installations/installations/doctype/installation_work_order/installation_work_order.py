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
	"""The crew of a Work Order as a list of {team_member, member_name, role}.

	Works with a Work Order Document or any dict-like with a "team" list
	whose rows expose .get() (child rows and plain dicts both do).
	"""
	assignments = []
	for row in work.get("team") or []:
		for field, role in TEAM_COLUMNS:
			member = row.get(field)
			if not member:
				continue
			assignments.append(
				frappe._dict(
					team_member=member,
					member_name=row.get(field + "_name") or member,
					role=role,
				)
			)
	return assignments


def team_member_ids(work):
	"""The set of Installation Team Member names assigned to a Work Order."""
	return {row.team_member for row in team_assignments(work)}


def team_role_of(work, member):
	"""The role ("Technician" / "Driver" / "Assistant") of a member on a
	Work Order, or None when the member is not on the team."""
	for row in team_assignments(work):
		if row.team_member == member:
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
		self.set_team_member_names()
		self.validate_team()
		self.validate_work_approval()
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

	def onload(self):
		from installations.installations.api.visit_summary import collection_options, visit_summary

		self.set_onload("visit_summary", visit_summary(self))
		self.set_onload("collection_options", collection_options(self))

	def validate_collections(self):
		"""Collections tab: each row is a field collection that creates
		a voucher at Finish Work — a SUBMITTED custody Journal Entry
		for cash (the money moves at once, Osama 2026-11-30: "مرحلة
		مش مسودة"), a DRAFT receipt Payment Entry for Insta / Wallet
		for Accounts to review.

		- The collector must be a Technician/Driver assigned to this
		  order, the amount positive, the mode of payment enabled.
		- Only a Technician/Driver assigned to this order may change
		  the collections. Managers and accounts see the tab read-only,
		  so a save that changes a row by anyone else is refused.
		- Each person records their own collections: the driver and
		  the technician each have their own login, and no one can
		  record a collection in someone else's name. A new row, or a
		  row whose collector is changed, must name the user who is
		  logged in.
		- A row whose voucher (Payment Entry or Journal Entry) is
		  already submitted (approved by Accounts) cannot be changed
		  or deleted.
		"""
		from frappe.utils import flt

		from installations.installations.api.schedule_access import team_members_for_user

		collectors = {row.team_member for row in team_assignments(self) if row.role in ("Technician", "Driver")}
		my_members = set(team_members_for_user(frappe.session.user))
		previous = self.get_doc_before_save()
		old_rows = {}
		if previous:
			for row in previous.get("collections") or []:
				old_rows[row.name] = row
		changed = False
		for row in self.get("collections") or []:
			if not row.collector and my_members:
				# A blank collector defaults to the person recording
				# it. The client auto-fills it when a row is added,
				# but a stale form can leave it blank — never save a
				# row without a collector.
				mine = my_members & collectors
				row.collector = next(iter(mine), None) if mine else next(iter(my_members), None)
			if not row.collector or row.collector not in collectors:
				frappe.throw(_("Choose a technician or driver assigned to this work order."))
			if flt(row.amount) <= 0:
				frappe.throw(_("Enter a positive collected amount."))
			if not row.mode_of_payment:
				frappe.throw(_("Choose an enabled mode of payment."))
			old = old_rows.get(row.name)
			if old is None or old.collector != row.collector:
				# A new row, or a row given a different collector,
				# must name the person who is logged in — no one
				# records a collection in someone else's name. (A
				# backfill or system save runs as the technician whose
				# receipts these are, so it passes the same check.)
				if my_members and row.collector not in my_members:
					frappe.throw(_("A collection must be recorded in the name of the user who is logged in."))
			if old is None or flt(old.amount) != flt(row.amount) or old.collector != row.collector or old.mode_of_payment != row.mode_of_payment:
				changed = True
				if old and old.mode_of_payment != row.mode_of_payment:
					# The payment method is set when the row is added
					# and cannot be changed after that (Osama,
					# 2026-11-30, WO-41). Only the amount can be
					# corrected after adding. The collector is
					# locked the same way (it must stay the person
					# who is logged in — enforced above and by the
					# grid). A mirrored row is locked entirely by
					# the Field Receipt check below.
					frappe.throw(_("You cannot change the payment method after adding a collection. Only the amount can be edited."))
				if old and old.payment_entry:
					pe_status = frappe.db.get_value("Payment Entry", old.payment_entry, "docstatus")
					if pe_status == 1:
						frappe.throw(_("This collection is already approved and cannot be changed."))
				if old and old.journal_entry:
					je_status = frappe.db.get_value("Journal Entry", old.journal_entry, "docstatus")
					if je_status == 1:
						frappe.throw(_("This collection is already approved and cannot be changed."))
				if old and old.field_receipt:
					# A row mirrored from a Field Receipt follows the
					# receipt — its values cannot be edited here; the
					# receipt itself is the record to change. A
					# submitted receipt locks the row entirely.
					fr_status = frappe.db.get_value("Installation Field Receipt", old.field_receipt, "docstatus")
					if fr_status == 1:
						frappe.throw(_("This collection is already approved and cannot be changed."))
					frappe.throw(_("This collection was recorded from the receipt entry and cannot be changed here."))
		current_names = {row.name for row in self.get("collections") or []}
		for name, old in old_rows.items():
			if name not in current_names:
				changed = True
				if old.payment_entry:
					pe_status = frappe.db.get_value("Payment Entry", old.payment_entry, "docstatus")
					if pe_status == 1:
						frappe.throw(_("This collection is already approved and cannot be changed."))
				if old.journal_entry:
					je_status = frappe.db.get_value("Journal Entry", old.journal_entry, "docstatus")
					if je_status == 1:
						frappe.throw(_("This collection is already approved and cannot be changed."))
				if old.field_receipt:
					fr_status = frappe.db.get_value("Installation Field Receipt", old.field_receipt, "docstatus")
					if fr_status == 1:
						frappe.throw(_("This collection is already approved and cannot be changed."))
		if changed:
			if not (my_members & collectors):
				frappe.throw(_("Only the assigned technician or driver can change the collections."))

	def on_update(self):
		self.sync_collection_payment_entries()
		self.create_close_draft_entries()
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
		prev_members = team_member_ids(previous) if previous else set()
		prev_status = previous.get("status") if previous else None
		new_members = team_member_ids(self)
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
			notify_members,
		)

		notify_members(targets, subject, self.name, exclude_user=frappe.session.user)
		# FCM push to the same crew (Osama, 2026-12-02): best-effort,
		# never blocks the notification or the save.
		try:
			from installations.installations.api.fcm_push import push_to_members

			push_to_members(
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
		# manager with no Team Member row or no token is skipped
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
		"""When the technician presses Finish Work (the transition to
		Done - Pending Approval), create the voucher for each
		collections row that has none yet (Osama, 2026-11-30): a
		SUBMITTED custody Journal Entry for cash (the money moves at
		once — "مرحلة مش مسودة"), a DRAFT receipt Payment Entry for
		Insta / Wallet for Accounts to review. A failure is logged,
		never blocks the finish — see create_finish_work_vouchers()
		in api/collection_payments.py."""
		if self.status != "Done - Pending Approval":
			return
		previous = self.get_doc_before_save()
		if previous and previous.get("status") == "Done - Pending Approval":
			return
		from installations.installations.api.collection_payments import (
			create_finish_work_vouchers as _create_finish_work_vouchers,
		)

		_create_finish_work_vouchers(self)

	def create_close_draft_entries(self):
		"""When the order closes, make a draft receipt Payment Entry
		directly for any collection that does not have one yet (Osama,
		2026-11-30). The approval/close is not linked to the money:
		the draft goes from the customer to the collector's custody
		account, and Accounts reviews and submits it afterwards.

		Only runs on the transition TO Closed. Direct Collections
		rows already get their draft voucher from
		sync_collection_payment_entries; this covers the Field
		Receipt rows (mirrored in the tab), which settle through the
		receipt and otherwise have no voucher until the cashier
		settles them by hand. A receipt that already has a voucher,
		or a non-cash receipt with no configured default account,
		is left alone (the failure is logged, never blocks the
		close).
		"""
		if self.status != "Closed":
			return
		previous = self.get_doc_before_save()
		if previous and previous.get("status") == "Closed":
			return
		from installations.installations.doctype.installation_field_receipt.installation_field_receipt import (
			settle_receipt,
		)

		for receipt in frappe.get_all(
			"Installation Field Receipt",
			filters={"work_order": self.name, "docstatus": 0},
			fields=["name", "payment_entry"],
		):
			if receipt.get("payment_entry"):
				continue
			try:
				settle_receipt(receipt.name)
			except Exception:
				# The close must not be blocked by a money problem
				# (e.g. a cheque mode with no default account) —
				# Accounts sees the error and creates the voucher
				# by hand from the receipt.
				frappe.log_error(
					"Close draft entry failed for receipt {0} on {1}".format(
						receipt.name, self.name
					),
					"Installation Work Order close draft entry",
				)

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
		# A deleted mirrored row also drops its draft Field Receipt,
		# so the receipt and the tab stay in step.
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
				if old.field_receipt:
					fr_status = frappe.db.get_value("Installation Field Receipt", old.field_receipt, "docstatus")
					if fr_status == 0:
						frappe.delete_doc("Installation Field Receipt", old.field_receipt, ignore_permissions=True)
		for row in self.get("collections") or []:
			# A row mirrored from a Field Receipt settles through the
			# receipt itself — it must not get a second
			# voucher here.
			if row.field_receipt:
				continue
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

		- A submitted Sales Invoice must exist for the Work Order, unless
		  a manager explicitly ticked Close Without Invoice.
		- The money is NOT a close gate (Osama, 2026-11-30): the
		  approval/close is not linked to the money being supplied.
		  When the order closes, a draft receipt Payment Entry is
		  created directly for any unsettled collection (see
		  create_close_draft_entries, called from on_update) — from
		  the customer to the collector's custody account — and
		  Accounts reviews and submits it afterwards. So a draft
		  Field Receipt, a Collections row whose voucher is still a
		  draft, or cash not yet deposited to the main treasury does
		  NOT block closing.
		"""
		if not self.get("close_without_invoice"):
			has_invoice = frappe.db.exists(
				"Sales Invoice",
				{"custom_installation_work_order": self.name, "docstatus": 1, "is_return": 0},
			)
			if not has_invoice and self.get("sales_invoice"):
				has_invoice = (
					frappe.db.get_value("Sales Invoice", self.sales_invoice, "docstatus") == 1
				)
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
			from installations.installations.api.sales_order import (
				INSTALLATION_BUNDLES,
			)

			bundle_items = {
				row.bundle_item for row in (self.get("bundle_components") or [])
			}
			bundle_items |= set(INSTALLATION_BUNDLES)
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
			from installations.installations.api.sales_order import (
				INSTALLATION_BUNDLES,
				INSTALLATION_SERVICE_ITEM,
			)

			count = self.get("installation_count_override")
			if not count:
				lines = self.get("sales_items", [])
				bundle_items = {
					row.bundle_item
					for row in (self.get("bundle_components") or [])
				}
				bundle_items |= set(INSTALLATION_BUNDLES)
				count = sum(
					flt(row.qty)
					for row in lines
					if row.item_code in bundle_items
				) or sum(
					flt(row.qty)
					for row in lines
					if row.item_code == INSTALLATION_SERVICE_ITEM
				)
				if not count and self.installation_job_type == "External Installation":
					count = 1
			technicians = [
				row.technician
				for row in (self.get("team") or [])
				if row.technician
			]
			for member in technicians:
				self.append(
					"execution_quantities",
					{
						"team_member": member,
						"role": "Technician",
						"qty": int(count or 1),
					},
				)

	def set_team_member_names(self):
		# Show each team member by name, not by code. fetch_from covers
		# the form; this guarantees the stored value on every save.
		for row in self.get("team") or []:
			for field, _role in TEAM_COLUMNS:
				member = row.get(field)
				if not member:
					continue
				name = frappe.db.get_value(
					"Installation Team Member", member, "member_name"
				)
				if name:
					row.set(field + "_name", name)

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

		# Once the work is finished (Done - Pending Approval or
		# Closed) the executing team is fixed — not even a supervisor
		# may change who did the work (Osama, 2026-11-30).
		if self.status in ("Done - Pending Approval", "Closed") and assignments(self) != assignments(previous):
			frappe.throw(_("The team cannot be changed after the work is finished."))
		if _is_manager(frappe.session.user):
			return

		if assignments(self) != assignments(previous):
			frappe.throw(_("Only installation supervisors can change the assigned team."), frappe.PermissionError)

	def validate_team(self):
		"""The crew is one or more rows, each with three columns:
		Technician, Driver, Assistant — so a Work Order can carry more
		than one Technician, Driver or Assistant when the job needs it.
		Any one person on any row is enough — picking a technician does
		not require a driver or an assistant, and vice versa. An order
		fresh from a Sales Order has no crew yet (status Open), so an
		empty team is allowed while the order is still Open. But an order
		cannot move forward (Assigned / In Progress / ...) with nobody
		on the team.
		"""
		rows = [
			row
			for row in (self.get("team") or [])
			if row.get("technician") or row.get("driver") or row.get("assistant")
		]
		# Drop rows that are entirely empty.
		self.set("team", rows)
		# Each person may appear only once on the team, and only in the
		# column matching their own role. This is the backstop for the
		# form pickers, which filter by role and hide members already
		# picked — a value typed in directly bypasses the pickers.
		seen = {}
		for row in rows:
			for field, role in TEAM_COLUMNS:
				member = row.get(field)
				if not member:
					continue
				label = (
					row.get(field + "_name")
					or frappe.db.get_value(
						"Installation Team Member", member, "member_name"
					)
					or member
				)
				if member in seen:
					frappe.throw(
						_(
							"Team member {0} is already on this work order's team. Each person can only be added once."
						).format(label),
					title=_("Duplicate team member"),
				)
				seen[member] = role
				member_role = frappe.db.get_value(
					"Installation Team Member", member, "role"
				)
				if member_role and member_role != role:
					frappe.throw(
						_("The {0} column accepts only members whose role is {0}.").format(_(role)),
						title=_("Wrong role"),
					)
		if not rows and self.get("status") not in (None, "Open", "Cancelled"):
			frappe.throw(
				_("Assign a team member to the team before moving the work order forward."),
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
