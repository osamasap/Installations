import frappe
from frappe.model.document import Document


class InstallationReportSuggestion(Document):
    """One suggested sentence for the technician's work report.

    Maintained from Installation Settings (Work Report Suggestions
    table) so the list can be changed from the Desk without
    rebuilding the app. Served to the Flutter app by
    api.work_order.get_report_suggestions.
    """
