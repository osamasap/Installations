# Copyright (c) 2026, osamasap
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class InstallationAppointment(Document):
	def validate(self):
		if self.starts_on and self.ends_on and self.ends_on <= self.starts_on:
			frappe.throw(_("End must be after Start."))
		if not self.work_order:
			return
		wo = frappe.db.get_value(
			"Installation Work Order",
			self.work_order,
			["status", "customer"],
			as_dict=True,
		)
		if not wo:
			return
		if wo.status == "Cancelled":
			frappe.throw(_("Cannot create an appointment for a cancelled Work Order."))
		if not self.customer:
			self.customer = wo.customer
		# A new appointment starts with the Work Order's crew; the manager
		# can change any of the three on the appointment itself.
		if not (self.technician or self.driver or self.assistant):
			team = frappe.get_all(
				"Installation Work Order Team",
				filters={
					"parenttype": "Installation Work Order",
					"parentfield": "team",
					"parent": self.work_order,
				},
				fields=["technician", "driver", "assistant"],
				order_by="idx asc",
				limit=1,
			)
			if team:
				self.technician = self.technician or team[0].technician
				self.driver = self.driver or team[0].driver
				self.assistant = self.assistant or team[0].assistant
