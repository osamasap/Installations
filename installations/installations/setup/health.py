"""Warn-only installation health check.

Reports configuration the administrator still has to choose. It never
creates accounts or master data and never blocks a migrate.
"""

import frappe
from frappe import _

from installations.installations.setup import config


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
    row = (
        frappe.db.get_value(
            "Account",
            account,
            ["company", "is_group", "disabled", "account_type"],
            as_dict=True,
        )
        if account
        else None
    )
    # The cash Journal Entry carries the collecting Employee as party, so
    # ERPNext requires the collections account type to be Receivable.
    account_ok = bool(
        row
        and row.company == company
        and not row.is_group
        and not row.disabled
        and row.account_type == "Receivable"
    )
    check(
        "collections_account", account_ok,
        _(
            "Choose the Default Technicians Collections Account on the Company Installations tab. "
            "It must be a Receivable-type account so cash collections can carry "
            "the collecting employee as party."
        ),
    )
    check(
        "collections_account_distinct",
        bool(account)
        and account != config.company_value(company, "default_receivable_account"),
        _(
            "The Default Technicians Collections Account is the same as the "
            "default receivable account; a dedicated Receivable-type account "
            "keeps technician custody separate from customer debtors."
        ),
    )
    check(
        "receivable_account", bool(config.company_value(company, "default_receivable_account")),
        _("Choose the Company default receivable account."),
    )
    check(
        "consumer_customer_group",
        bool(config.consumer_customer_group(company)),
        _(
            "Choose the Consumer Customer Group on the Company "
            "Installations tab. Until then, no Sales Order creates a "
            "work order automatically."
        ),
    )
    slot_labels = {
        "technician": "Technician Designation",
        "driver": "Driver Designation",
        "assistant": "Assistant Designation",
    }
    for slot, label in slot_labels.items():
        designation = config.mapped_designation(company, slot)
        check(
            "designation_mapping:{0}".format(slot), bool(designation),
            _(
                "Choose the {0} on the Company Installations tab."
            ).format(_(label)),
        )
        if designation:
            active = frappe.db.count(
                "Employee",
                {
                    "designation": designation,
                    "status": "Active",
                    "company": company,
                },
            )
            check(
                "designation_employees:{0}".format(slot), active > 0,
                _(
                    "Add at least one active employee with designation {0}."
                ).format(designation),
            )

    # Payment methods are untouched by the app: a non-cash collection
    # posts to the mode's own default account when the administrator set
    # one, otherwise to the Company default bank/cash account chosen in
    # the setup wizard. Warn only when neither exists.
    fallback = frappe.db.get_value(
        "Company", company, "default_bank_account"
    ) or frappe.db.get_value("Company", company, "default_cash_account")
    missing_modes = []
    if not fallback:
        for mode in frappe.get_all(
            "Mode of Payment", filters={"enabled": 1}, fields=["name", "type"]
        ):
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
        _(
            "Set a default account for these modes of payment, or choose a "
            "default bank account on the Company: {0}"
        ).format(", ".join(missing_modes)),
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
