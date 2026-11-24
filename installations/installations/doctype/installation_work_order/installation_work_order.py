import frappe
from frappe import _
from frappe.model.document import Document


class InstallationWorkOrder(Document):
	def validate(self):
		# Once a Work Order is Closed or Cancelled it is frozen: no field
		# may be changed. This guard runs first so a closed order cannot
		# be edited through the Desk, the technician page (save_work) or
		# any API. The act of closing/cancelling itself is not blocked:
		# when the status is being changed TO Closed/Cancelled, the
		# stored status is still the previous (open) one.
		previous = self.get_doc_before_save()
		if previous and previous.get("status") in ("Closed", "Cancelled"):
			frappe.throw(_("A closed or cancelled work order cannot be changed."))
		self.validate_service_scope()
		from installations.installations.api.job_costing import set_order_costing

		set_order_costing(self)
		from installations.installations.doctype.installation_settings.installation_settings import apply_warehouse_defaults

		apply_warehouse_defaults(self)
		from installations.installations.api.parts_handover import validate_requested_parts

		validate_requested_parts(self)
		for row in self.get("used_parts", []):
			if not frappe.db.get_value("Item", row.item_code, "is_stock_item") or row.qty <= 0:
				frappe.throw(_("Select a stock item and a positive quantity for each used part."))
		previous = self.get_doc_before_save()
		if previous and previous.get("used_parts"):
			from installations.installations.api.warehouse import posted_rows

			complete = posted_rows(self.name)
			current = {row.name: (row.item_code, row.qty) for row in self.used_parts}
			for row in previous.used_parts:
				if row.name in complete and current.get(row.name) != (row.item_code, row.qty):
					frappe.throw(_("Cancel the stock entry before changing a posted usage row."))
		self.validate_materials_used()
		from installations.installations.api.visit_summary import update_service_prices

		update_service_prices(self)
		self.set_service_item_name()
		self.validate_team_edit_permission()
		self.set_team_member_names()
		self.validate_team()
		self.validate_work_approval()
		self.apply_location_link()
		if self.status in ("Closed", "Cancelled") and self.has_value_changed("status"):
			from installations.installations.api.custody import validate_closure

			validate_closure(self.name)
			if self.get("used_parts"):
				from installations.installations.api.warehouse import posted_rows

				complete = posted_rows(self.name)
				if any(row.name not in complete for row in self.used_parts):
					frappe.throw(_("Post the recorded used parts before closing."))
			if self.status == "Closed" and self.installation_job_type:
				if not self.get("work_approved"):
					frappe.throw(_("Approve the work before closing."))
		if self.status == "Done - Pending Approval" and self.has_value_changed("status"):
			# The technician must describe the work done (in the Work Done
			# field on this Work Order) before marking the order done.
			from frappe.utils import strip_html

			if not (strip_html(self.get("work_done") or "") or "").strip():
				frappe.throw(
					_("Describe the work done in the Work Done field before marking this work order Done - Pending Approval.")
				)

	def onload(self):
		from installations.installations.api.visit_summary import collection_options, visit_summary

		self.set_onload("visit_summary", visit_summary(self))
		self.set_onload("collection_options", collection_options(self))

	def validate_materials_used(self):
		"""Each used material must be available in the team custody warehouse.

		The custody warehouse (parts_custody_warehouse, from Settings) is the
		warehouse the team draws from. A material row is only allowed when
		the item is a stock item present in that warehouse with at least
		the requested quantity (Bin actual_qty). Quantities of the same
		item across rows are summed before comparing.

		This validates availability only: it does NOT deduct stock. Stock
		is deducted only by posting a consumption Stock Entry (the same
		manual pattern as used_parts), so posting remains a separate step.
		"""
		rows = self.get("materials_used", [])
		if not rows:
			return
		custody = self.get("parts_custody_warehouse")
		if not custody:
			frappe.throw(
				_("Set the team custody warehouse in Installation Settings before adding used materials."),
				title=_("Custody warehouse required"),
			)
		from frappe.utils import flt

		# Sum quantities per item (the same item may appear in several rows).
		needed = {}
		for row in rows:
			if not row.get("item_code"):
				frappe.throw(_("Select an item in every used material row."))
			if flt(row.get("qty")) <= 0:
				frappe.throw(_("Enter a positive quantity in every used material row."))
			needed[row.item_code] = needed.get(row.item_code, 0) + flt(row.qty)
		for item_code, qty in needed.items():
			if not frappe.db.get_value("Item", item_code, "is_stock_item"):
				frappe.throw(
					_("Item {0} is not a stock item.").format(item_code),
					title=_("Used material"),
				)
			available = frappe.db.get_value(
				"Bin", {"item_code": item_code, "warehouse": custody}, "actual_qty"
			)
			if available is None or flt(available) <= 0:
				frappe.throw(
					_("Item {0} is not available in the custody warehouse {1}.").format(
						item_code, custody
					),
					title=_("Not in custody warehouse"),
				)
			if flt(qty) > flt(available):
				frappe.throw(
					_(
						"The quantity of {0} ({1}) is more than the available quantity in the custody warehouse {2} ({3})."
					).format(item_code, qty, custody, available),
					title=_("Not enough in custody warehouse"),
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

	def set_service_item_name(self):
		# Show the service item by its name, not its code. fetch_from covers
		# the form; this guarantees the stored value on every save (including
		# Work Orders created by the Sales Order trigger or manually).
		if self.get("service_item"):
			name = frappe.db.get_value("Item", self.service_item, "item_name")
			if name:
				self.service_item_name = name

	def set_team_member_names(self):
		# Show each team member by name, not by code. fetch_from covers
		# the form; this guarantees the stored value on every save.
		for row in self.get("team") or []:
			if row.get("team_member"):
				name = frappe.db.get_value(
					"Installation Team Member", row.team_member, "member_name"
				)
				if name:
					row.member_name = name

	def validate_team_edit_permission(self):
		from installations.installations.api.schedule_access import _is_manager

		if _is_manager(frappe.session.user):
			return
		previous = self.get_doc_before_save()
		def assignments(doc):
			return [(row.team_member, row.role) for row in doc.get("team", [])] if doc else []

		if assignments(self) != assignments(previous):
			frappe.throw(_("Only installation supervisors can change the assigned team."), frappe.PermissionError)

	def validate_team(self):
		"""The crew must include at least one Technician.

		A Driver is optional, and one or more Assistants are optional.
		An order fresh from a Sales Order has no crew yet (status Open),
		so an empty team is allowed while the order is still Open. But
		once a crew is assigned, at least one row must be a Technician,
		and an order cannot move forward (Assigned / In Progress / ...)
		without a Technician on the team.
		"""
		team = [
			row for row in (self.get("team") or []) if row.get("team_member")
		]
		# Each person may appear only once on the team. This is the
		# backstop for the form picker, which hides members already on
		# the team — a value typed in directly bypasses the picker.
		seen = set()
		for row in team:
			member = row.get("team_member")
			if member in seen:
				label = (
					row.get("member_name")
					or frappe.db.get_value(
						"Installation Team Member", member, "member_name"
					)
					or member
				)
				frappe.throw(
					_(
						"Team member {0} is already on this work order's team. Each person can only be added once."
					).format(label),
					title=_("Duplicate team member"),
				)
			seen.add(member)
		roles = [row.get("role") for row in team]
		if team and "Technician" not in roles:
			frappe.throw(
				_("The team must include at least one Technician."),
				title=_("Technician required"),
			)
		if not team and self.get("status") not in (None, "Open", "Cancelled"):
			frappe.throw(
				_("Assign a Technician to the team before moving the work order forward."),
				title=_("Technician required"),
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
