"""Optional FCM push delivery for the technician app.

The service-account key path is deployment configuration in site config
(``installations_fcm_service_account_path``), never a path baked into
code and never stored in Git. Push is best-effort: a missing key or a
failed send never blocks a workflow transition or a save. Tokens FCM reports as invalid are cleared from Employee records.
"""

import frappe

from installations.installations.setup import config

FCM_SCOPE = ["https://www.googleapis.com/auth/firebase.messaging"]
FCM_URL_TEMPLATE = "https://fcm.googleapis.com/v1/projects/{project_id}/messages:send"

_credentials = None


def _load_credentials():
    """Service-account credentials, cached in the process. The key
    path is a single constant; the project id comes from the key
    itself. Never logs the key."""
    global _credentials
    if _credentials is None:
        path = config.fcm_service_account_path()
        if not path:
            raise RuntimeError("FCM is not configured")
        from google.oauth2 import service_account

        _credentials = service_account.Credentials.from_service_account_file(
            path, scopes=FCM_SCOPE
        )
    return _credentials


def get_access_token():
    """OAuth2 access token for FCM. Returns the token string, or None
    when the key is missing/unreadable. Never raises, never logs it."""
    try:
        creds = _load_credentials()
        if not creds.valid:
            from google.auth.transport.requests import Request as GoogleAuthRequest

            creds.refresh(GoogleAuthRequest())
        return creds.token
    except Exception:
        frappe.log_error("FCM: could not obtain an access token", "FCM push")
        return None


def _clear_stored_token(token):
    """Clear an invalid Employee FCM token so it is not retried."""
    if not token:
        return
    try:
        if frappe.db.has_column("Employee", "custom_installations_fcm_token"):
            for name in frappe.get_all(
                "Employee",
                filters={"custom_installations_fcm_token": token},
                pluck="name",
            ):
                frappe.db.set_value("Employee", name, "custom_installations_fcm_token", "")
    except Exception:
        frappe.log_error("FCM: could not clear an invalid token", "FCM push")


def send_push(token, title, body, data=None):
    """Send one FCM push to one device token. Returns {"ok": True} or
    {"ok": False, "error": ...}. Never raises. On UNREGISTERED /
    NOT_FOUND the stored token is cleared."""
    token = (token or "").strip()
    if not token:
        return {"ok": False, "error": "no token"}
    access = get_access_token()
    if not access:
        return {"ok": False, "error": "no access token"}
    try:
        creds = _load_credentials()
        project_id = creds.project_id
    except Exception:
        return {"ok": False, "error": "no project id"}
    message = {
        "message": {
            "token": token,
            "notification": {"title": title, "body": body},
            "data": {str(k): str(v) for k, v in (data or {}).items()},
        }
    }
    try:
        import requests

        resp = requests.post(
            FCM_URL_TEMPLATE.format(project_id=project_id),
            headers={
                "Authorization": "Bearer " + access,
                "Content-Type": "application/json",
            },
            json=message,
            timeout=15,
        )
    except Exception as e:
        frappe.log_error("FCM send failed: %s" % e, "FCM push")
        return {"ok": False, "error": "request failed"}
    if resp.status_code == 200:
        return {"ok": True}
    status = None
    detail = ""
    try:
        err = resp.json().get("error", {})
        status = err.get("status")
        detail = err.get("message", "")
    except Exception:
        detail = resp.text[:200]
    if status in ("NOT_FOUND", "UNREGISTERED"):
        _clear_stored_token(token)
        return {"ok": False, "error": "unregistered", "cleared": True}
    frappe.log_error(
        "FCM send failed (%s): %s" % (resp.status_code, detail), "FCM push"
    )
    return {"ok": False, "error": status or str(resp.status_code)}


def _employees_for_user(user):
    if not user or user in ("Guest", "Administrator"):
        return set()
    return set(frappe.get_all("Employee", filters={"user_id": user}, pluck="name"))


def push_to_employees(employees, title, body, data=None, exclude_user=None):
    """Push to assigned Employees' registered device tokens. Best-effort."""
    try:
        targets = {employee for employee in (employees or []) if employee}
        if exclude_user:
            targets -= _employees_for_user(exclude_user)
        tokens = set()
        for employee in targets:
            token = frappe.db.get_value(
                "Employee", employee, "custom_installations_fcm_token"
            )
            if token:
                tokens.add(token)
        for token in tokens:
            send_push(token, title, body, data)
    except Exception:
        frappe.log_error("FCM push to employees failed", "FCM push")


def push_to_users(users, title, body, data=None, exclude_user=None):
    """Push to Users through their linked Employee token. Best-effort."""
    try:
        employees = set()
        for user in users or []:
            if not user or user == exclude_user:
                continue
            employees |= _employees_for_user(user)
        push_to_employees(employees, title, body, data)
    except Exception:
        frappe.log_error("FCM push to users failed", "FCM push")
