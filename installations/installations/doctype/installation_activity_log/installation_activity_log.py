import frappe
from frappe import _
from frappe.model.document import Document


class InstallationActivityLog(Document):
    """One immutable entry in the Installations department log.

    Owner rule (2026-12-13): the log is for viewing only. Entries are
    written exclusively by server hooks (api/activity_log) with the
    ``in_installation_activity_log`` flag set; nobody — manager,
    supervisor or Administrator — can create, edit or delete an entry
    through the Desk or the API.
    """

    def before_insert(self):
        if not frappe.flags.get("in_installation_activity_log"):
            frappe.throw(
                _("The installation activity log is view-only."),
                frappe.PermissionError,
            )

    def validate(self):
        if not self.is_new() and not frappe.flags.get(
            "in_installation_activity_log"
        ):
            frappe.throw(
                _("The installation activity log is view-only."),
                frappe.PermissionError,
            )

    def on_trash(self):
        frappe.throw(
            _("The installation activity log is view-only."),
            frappe.PermissionError,
        )
