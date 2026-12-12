"""Warn-only installation health check.

Reports configuration the administrator still has to choose. It never
creates accounts or master data and never blocks a migrate.
"""

import frappe
from frappe import _

from installations.installations.setup import config
from installations.installations.setup.designations import INSTALLATION_DESIGNATIONS


@frappe.whitelist()
def get_installations_health(company=None):
    roles = set(frappe.get_roles())
    if not roles.intersection({"System Manager", "Installation Manager"}):
        frappe.throw(_("Only a manager can run the installations health check."), frappe.PermissionError)

    company = company or config.default_company()
    warnings = []
    checks = []

    def check(name, ok, message):
        checks.append({"check": name, "ok": bool(ok), "message": message})
        if not ok:
            warnings.append(message)

    check("company", bool(company), _("Choose a default company."))
    account = config.collections_account(company)
    account_ok = bool(account) and frappe.db.get_value(
        "Account", account, ["company", "is_group", "disabled"], as_dict=True
    )
    if account_ok:
        row = frappe.db.get_value("Account", account, ["company", "is_group", "disabled"], as_dict=True)
        account_ok = row.company == company and not row.is_group and not row.disabled
    check(
        "collections_account", account_ok,
        _("Choose the Default Technicians Collections Account on the Company."),
    )
    check(
        "receivable_account", bool(config.company_value(company, "default_receivable_account")),
        _("Choose the Company default receivable account."),
    )
    check(
        "commercial_customer_groups", bool(config.commercial_customer_groups(company)),
        _("Choose the commercial customer groups on the Company, if commercial customers should not get automatic work orders."),
    )
    check(
        "regular_price_list", bool(config.price_list_for_customer_type(company, "Regular")),
        _("Choose the installation regular price list on the Company."),
    )
    check(
        "commercial_price_list", bool(config.price_list_for_customer_type(company, "Commercial")),
        _("Choose the installation commercial price list on the Company."),
    )
    check(
        "default_service_item", bool(config.default_service_item(company)),
        _("Choose the installation default service item on the Company."),
    )
    check(
        "service_item_group", bool(config.service_item_group(company)),
        _("Choose the installation service item group on the Company."),
    )

    for designation in INSTALLATION_DESIGNATIONS:
        exists = frappe.db.exists("Designation", designation)
        active = frappe.db.count("Employee", {"designation": designation, "status": "Active"}) if exists else 0
        check(
            "designation:{0}".format(designation), exists and active > 0,
            _("Add at least one active employee with designation {0}.").format(designation),
        )

    # Every enabled non-cash mode used for collections needs its own default
    # account; Installations posts to that account and nowhere else.
    missing_modes = []
    for mode in frappe.get_all("Mode of Payment", filters={"enabled": 1}, fields=["name", "type"]):
        if mode.type == "Cash":
            continue
        default = frappe.db.get_value(
            "Mode of Payment Account",
            {"parent": mode.name, "company": company},
            "default_account",
        )
        if not default:
            missing_modes.append(mode.name)
    check(
        "mode_of_payment_defaults", not missing_modes,
        _("Set a default account for these modes of payment: {0}").format(", ".join(missing_modes)),
    )

    legacy_fields = [
        field for field in (
            "Company-custom_default_instapay_account",
            "Company-custom_default_electronic_wallet_account",
            "Mode of Payment-custom_installation_collection_channel",
        )
        if frappe.db.exists("Custom Field", field)
    ]
    check(
        "legacy_collection_fields", not legacy_fields,
        _("Legacy collection account fields are still present and should be removed in the clean version: {0}").format(", ".join(legacy_fields)),
    )
    check(
        "fcm", bool(config.fcm_service_account_path()),
        _("Mobile push is not configured (installations_fcm_service_account_path in site config)."),
    )
    check(
        "map_tiles", bool(config.map_coverage_boxes()),
        _("Offline map coverage is not configured (installations_map_coverage_boxes in site config)."),
    )

    return {"company": company, "ok": not warnings, "warnings": warnings, "checks": checks}
