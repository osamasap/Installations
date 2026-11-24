import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from installations.installations.api.schedule_access import _is_manager, team_members_for_user


class InstallationExpenseRequest(Document):
    def validate(self):
        previous = self.get_doc_before_save()
        if self.is_new():
            self.status = "Pending Approval"
            self.review_notes = self.reviewed_by = self.journal_entry = None
        elif previous and (
            self.status != previous.status or self.journal_entry != previous.journal_entry
            or self.reviewed_by != previous.reviewed_by or self.review_notes != previous.review_notes
        ):
            frappe.throw(_("Use the review or disbursement action to change the request status."))
        if previous and previous.status != "Pending Approval":
            fields = ("request_date","team_member","work_order","company","category","amount","details")
            if any(self.has_value_changed(field) for field in fields):
                frappe.throw(_("An expense request cannot be edited after review."))
            return

        allowed = team_members_for_user(frappe.session.user)
        if not self.team_member and len(allowed) == 1:
            self.team_member = allowed[0]
        if not _is_manager(frappe.session.user) and self.team_member not in allowed:
            frappe.throw(_("You can only raise an expense request for your own crew record."), frappe.PermissionError)
        member = frappe.db.get_value("Installation Team Member", self.team_member, ["role","employee"], as_dict=True)
        if not member or member.role not in ("Driver","Technician"):
            frappe.throw(_("Expense requests are available to technicians and drivers."))
        self.requester_role = member.role
        company = frappe.db.get_value("Employee", member.employee, "company") if member.employee else None
        if self.work_order:
            from installations.installations.doctype.installation_work_order.installation_work_order import (
                team_assignments,
            )

            work = frappe.get_doc("Installation Work Order", self.work_order)
            work.check_permission("read")
            if not any(row.team_member == self.team_member for row in team_assignments(work)):
                frappe.throw(_("The requester must be assigned to the selected work order."))
            company = work.installation_company or company
        self.company = company or frappe.db.get_single_value("Installation Settings","company") or frappe.db.get_single_value(
            "Global Defaults","default_company")
        if not self.company or flt(self.amount) <= 0:
            frappe.throw(_("Enter a positive expense amount for a valid company."))
