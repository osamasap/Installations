"""FCM device-token registration for the Flutter technician app.

Storage only: the app calls register_device_token on login so the
server knows which device belongs to which team member. Push delivery
itself (Firebase Admin SDK / server key) comes later, once Osama
creates the Firebase project.
"""

import frappe


@frappe.whitelist()
def register_device_token(token, platform=None):
    """Store the caller's FCM device token on their Team Member record.

    Returns {"ok": True} when stored, {"ok": False, "reason": ...}
    otherwise. Never throws for a missing team member or a bad token:
    the app must keep working even when push is not set up.
    """
    user = frappe.session.user
    if user == "Guest":
        return {"ok": False, "reason": "no team member"}
    if not token or not str(token).strip():
        return {"ok": False, "reason": "missing token"}
    members = frappe.get_all(
        "Installation Team Member",
        filters={"login_user": user},
        pluck="name",
        limit=1,
    )
    if not members:
        return {"ok": False, "reason": "no team member"}
    frappe.db.set_value(
        "Installation Team Member", members[0], "fcm_token", str(token).strip()
    )
    return {"ok": True}
