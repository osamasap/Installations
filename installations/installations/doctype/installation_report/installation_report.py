import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class InstallationReport(Document):
    def validate(self):
        rows = self.get("execution_quantities", [])
        previous = self.get_doc_before_save()
        if self.status == "Approved" or (previous and previous.status == "Approved"):
            if not {"System Manager", "Installation Manager"}.intersection(frappe.get_roles()):
                frappe.throw(_("Only installation supervisors can approve or revise approved reports."))
        if not rows:
            if self.status == "Approved" and frappe.db.get_value(
                    "Installation Work Order", self.work_order, "installation_job_type") in (
                        "Sales Installation", "External Installation"):
                frappe.throw(_("Record actual installation quantities before approving the report."))
            return
        if not self.execution_date:
            frappe.throw(_("Enter the execution date."))
        work = frappe.get_doc("Installation Work Order", self.work_order)
        roles = {row.team_member: row.role for row in work.team}
        previous_rates = {row.team_member: flt(row.commission_rate)
                          for row in (previous.get("execution_quantities") or [])} if previous else {}
        seen = set()
        for row in rows:
            role = roles.get(row.team_member)
            if role not in ("Technician", "Driver", "Assistant") or row.team_member in seen:
                frappe.throw(_("Enter each assigned team member once in the execution quantities."))
            if row.qty <= 0 or flt(row.commission_rate) < 0:
                frappe.throw(_("Enter a positive device quantity and a nonnegative rate."))
            if flt(row.commission_rate):
                if (flt(row.commission_rate) != previous_rates.get(row.team_member, 0)
                        and not {"System Manager", "Installation Manager"}.intersection(frappe.get_roles())):
                    frappe.throw(_("Only installation supervisors can set commission rates."))
            row.role = role
            seen.add(row.team_member)
