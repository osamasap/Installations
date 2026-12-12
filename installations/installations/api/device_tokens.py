"""FCM device-token registration for the technician app.

The token is stored on the caller's Employee record in a restricted field.
Push delivery is optional and best-effort; missing configuration never
blocks core Work Order operation.
"""

import frappe


@frappe.whitelist()
def register_device_token(token, platform=None):
    """Store the caller's FCM token on their Employee record."""
    user = frappe.session.user
    if user == "Guest":
        return {"ok": False, "reason": "no employee"}
    if not token or not str(token).strip():
        return {"ok": False, "reason": "missing token"}
    employees = frappe.get_all(
        "Employee", filters={"user_id": user}, pluck="name", limit=2
    )
    if len(employees) != 1:
        return {"ok": False, "reason": "no employee"}
    values = {"custom_installations_fcm_token": str(token).strip()}
    if platform:
        values["custom_installations_fcm_platform"] = str(platform).strip()
    frappe.db.set_value("Employee", employees[0], values)
    return {"ok": True}
