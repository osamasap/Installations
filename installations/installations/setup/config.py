"""Company and site configuration for the portable Installations app.

Company configuration lives on the Installations tab the app adds to the
Company form: the consumer customer group, the designation mapping for
the technician/driver/assistant team slots, and the technicians
collections account. Every value is chosen by the administrator; the app
never assumes a group, designation, or account name. Site config holds
optional deployment integrations (FCM credentials, offline-map coverage
and an optional sales-role mapping). No function in this module creates
master data or accounts.
"""

import frappe


COLLECTIONS_ACCOUNT_FIELD = "custom_default_technicians_collections_account"
CONSUMER_CUSTOMER_GROUP_FIELD = "custom_installations_consumer_customer_group"

# Team slot -> Company field holding the Designation the administrator
# mapped to that slot. Assignment eligibility follows this mapping, never
# a fixed designation name.
DESIGNATION_MAPPING_FIELDS = {
    "technician": "custom_installations_technician_designation",
    "driver": "custom_installations_driver_designation",
    "assistant": "custom_installations_assistant_designation",
}
COLLECTOR_SLOTS = ("technician", "driver")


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


def consumer_customer_group(company=None):
    """Customer Group whose bundle Sales Orders auto-create Work Orders.

    Empty until the administrator chooses it on the Company
    Installations tab; while empty, nothing auto-creates.
    """
    return company_value(company, CONSUMER_CUSTOMER_GROUP_FIELD)


def designation_mapping(company=None):
    """{slot: Designation or None} as mapped by the administrator."""
    return {
        slot: company_value(company, fieldname)
        for slot, fieldname in DESIGNATION_MAPPING_FIELDS.items()
    }


def mapped_designation(company, slot):
    """The Designation mapped to one team slot, or None if unmapped."""
    fieldname = DESIGNATION_MAPPING_FIELDS.get((slot or "").strip().lower())
    if not fieldname:
        return None
    return company_value(company, fieldname)


def collector_designations(company=None):
    """Mapped designations allowed to collect (technician + driver)."""
    mapping = designation_mapping(company)
    return {mapping[slot] for slot in COLLECTOR_SLOTS if mapping.get(slot)}


def all_mapped_designations():
    """Union of mapped designations across every company (for filters)."""
    fields = list(DESIGNATION_MAPPING_FIELDS.values())
    if not all(frappe.db.has_column("Company", field) for field in fields):
        return set()
    values = set()
    for row in frappe.get_all("Company", fields=fields):
        values.update(row.get(field) for field in fields if row.get(field))
    return values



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


# Empty-map default frame: Giza and 6th of October (owner rule).
# [[south, west], [north, east]] covering Giza city through October/Zayed.
DEFAULT_MAP_BOUNDS = [[29.85, 30.85], [30.10, 31.25]]


def map_default_bounds():
    """Bounds framing an empty map; site config may override.

    ``installations_map_default_bounds`` as ``[[lat, lng], [lat, lng]]``.
    Otherwise the Giza + 6th of October frame above is used in every map.
    """
    configured = frappe.conf.get("installations_map_default_bounds")
    try:
        (south, west), (north, east) = configured
        bounds = [[float(south), float(west)], [float(north), float(east)]]
        if -90 <= bounds[0][0] < bounds[1][0] <= 90 and -180 <= bounds[0][1] < bounds[1][1] <= 180:
            return bounds
    except (TypeError, ValueError):
        pass
    return [list(corner) for corner in DEFAULT_MAP_BOUNDS]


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
    (south, west), (north, east) = map_default_bounds()
    return {"lat": (south + north) / 2, "lng": (west + east) / 2}


def map_user_agent():
    configured = frappe.conf.get("installations_map_user_agent")
    if configured:
        return configured
    site = getattr(frappe.local, "site", None) or "erpnext"
    return "Installations map tile cache ({0})".format(site)


