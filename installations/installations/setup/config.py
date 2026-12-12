"""Company and site configuration for the portable Installations app.

Business choices belong to the administrator, not to code. Company fields
hold the collections account, commercial customer groups, price lists and
service defaults. Site config holds optional deployment integrations
(FCM credentials, offline-map coverage and an optional sales-role mapping).
No function in this module creates master data or accounts.
"""

import frappe
from frappe import _


COLLECTIONS_ACCOUNT_FIELD = "custom_default_technicians_collections_account"
COMMERCIAL_GROUPS_FIELD = "custom_installations_commercial_customer_groups"
REGULAR_PRICE_LIST_FIELD = "custom_installations_regular_price_list"
COMMERCIAL_PRICE_LIST_FIELD = "custom_installations_commercial_price_list"
DEFAULT_SERVICE_ITEM_FIELD = "custom_installations_default_service_item"
SERVICE_ITEM_GROUP_FIELD = "custom_installations_service_item_group"
REPORT_SUGGESTIONS_FIELD = "custom_installations_report_suggestions"


def default_company():
    return frappe.defaults.get_global_default("company") or frappe.db.get_default("company")


def company_value(company, fieldname):
    company = company or default_company()
    if not company or not frappe.db.has_column("Company", fieldname):
        return None
    return frappe.db.get_value("Company", company, fieldname)


def company_currency(company=None):
    return company_value(company, "default_currency") or frappe.db.get_default("currency")


def collections_account(company=None):
    """The one Company account chosen for technicians' cash collections."""
    return company_value(company, COLLECTIONS_ACCOUNT_FIELD)


def commercial_customer_groups(company=None):
    company = company or default_company()
    if not company or not frappe.get_meta("Company").has_field(COMMERCIAL_GROUPS_FIELD):
        return []
    # Table MultiSelect rows live in the child DocType. Read them directly
    # so this helper also works before the Company meta cache is refreshed.
    if not frappe.db.table_exists("Installation Commercial Customer Group"):
        return []
    return frappe.get_all(
        "Installation Commercial Customer Group",
        filters={"parent": company, "parenttype": "Company", "parentfield": COMMERCIAL_GROUPS_FIELD},
        pluck="customer_group",
    )


def is_commercial_customer_group(company, customer_group):
    return bool(customer_group) and customer_group in set(commercial_customer_groups(company))


def price_list_for_customer_type(company, customer_type):
    field = COMMERCIAL_PRICE_LIST_FIELD if customer_type == "Commercial" else REGULAR_PRICE_LIST_FIELD
    return company_value(company, field)


def default_service_item(company=None):
    return company_value(company, DEFAULT_SERVICE_ITEM_FIELD)


def service_item_group(company=None):
    return company_value(company, SERVICE_ITEM_GROUP_FIELD)


def is_service_item(item_code, company=None):
    """Whether an item is the configured service item or in its group."""
    if not item_code:
        return False
    if item_code == default_service_item(company):
        return True
    group = service_item_group(company)
    return bool(group) and frappe.db.get_value("Item", item_code, "item_group") == group


def _site_config_list(key, default):
    value = frappe.conf.get(key)
    if value is None:
        return list(default)
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    return list(value)


def sales_privileged_roles():
    """Roles allowed to see all sales documents.

    Standard ERPNext roles are the portable default. A site that uses a
    role-mapping app may list its own roles in site config under
    ``installations_sales_privileged_roles``; Installations itself has no
    dependency on that app.
    """
    return set(_site_config_list(
        "installations_sales_privileged_roles",
        ["System Manager", "Sales Manager", "Accounts Manager", "Accounts User"],
    ))


def sales_manager_roles():
    return set(_site_config_list(
        "installations_sales_manager_roles",
        ["Sales Manager"],
    ))


def sales_user_roles():
    return set(_site_config_list(
        "installations_sales_user_roles",
        ["Sales User"],
    ))


def fcm_service_account_path():
    return frappe.conf.get("installations_fcm_service_account_path")


def map_tile_url_template():
    return frappe.conf.get("installations_map_tile_url_template")


def map_coverage_boxes():
    boxes = frappe.conf.get("installations_map_coverage_boxes") or []
    normalized = []
    for box in boxes:
        if isinstance(box, dict):
            normalized.append([
                float(box["min_lat"]), float(box["max_lat"]),
                float(box["min_lng"]), float(box["max_lng"]),
            ])
        else:
            values = list(box)
            if len(values) == 4:
                normalized.append([float(value) for value in values])
    return normalized


def map_context_boxes():
    boxes = frappe.conf.get("installations_map_context_boxes") or []
    normalized = []
    for box in boxes:
        values = list(box.values()) if isinstance(box, dict) else list(box)
        if len(values) == 4:
            normalized.append([float(value) for value in values])
    return normalized


def map_default_center():
    """Configured map center, derived from coverage when not explicit.

    Site config may set ``installations_map_default_center`` as
    ``[lat, lng]`` or ``{"lat": ..., "lng": ...}``.  Otherwise the center
    of the configured offline-map coverage is used.  Returns ``None`` when
    neither is configured; callers must show a neutral empty state rather
    than inventing a city.
    """
    configured = frappe.conf.get("installations_map_default_center")
    lat = lng = None
    if isinstance(configured, dict):
        lat, lng = configured.get("lat"), configured.get("lng")
    elif isinstance(configured, (list, tuple)) and len(configured) == 2:
        lat, lng = configured
    if lat is not None and lng is not None:
        try:
            lat, lng = float(lat), float(lng)
        except (TypeError, ValueError):
            lat = lng = None
        else:
            if -90 <= lat <= 90 and -180 <= lng <= 180:
                return {"lat": lat, "lng": lng}
    boxes = map_coverage_boxes()
    if not boxes:
        return None
    min_lat = min(box[0] for box in boxes)
    max_lat = max(box[1] for box in boxes)
    min_lng = min(box[2] for box in boxes)
    max_lng = max(box[3] for box in boxes)
    return {"lat": (min_lat + max_lat) / 2, "lng": (min_lng + max_lng) / 2}


def map_user_agent():
    configured = frappe.conf.get("installations_map_user_agent")
    if configured:
        return configured
    site = getattr(frappe.local, "site", None) or "erpnext"
    return "Installations map tile cache ({0})".format(site)


@frappe.whitelist()
def get_customer_type_config(company=None, customer=None):
    """Narrow configuration used by Quotation/Sales Invoice client code."""
    if frappe.session.user == "Guest":
        frappe.throw(_("Please log in."), frappe.PermissionError)
    company = company or default_company()
    customer_group = None
    if customer:
        customer_group = frappe.db.get_value("Customer", customer, "customer_group")
    return {
        "company": company,
        "customer_group": customer_group,
        "is_commercial": is_commercial_customer_group(company, customer_group),
        "regular_price_list": price_list_for_customer_type(company, "Regular"),
        "commercial_price_list": price_list_for_customer_type(company, "Commercial"),
    }
