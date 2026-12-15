# Customer mobile numbers: two mobiles on the Customer itself.
# (Osama, 2026-12-02)
#
# Mobile 1 is MANDATORY, Mobile 2 is OPTIONAL. Neither may repeat across
# customers (a number used as anyone's Mobile 1 or Mobile 2 cannot be
# used by another customer). Both must be Egyptian mobiles: exactly 11
# digits, starting with 0.
#
# The mobiles live on the Customer itself (Custom Fields custom_mobile_1
# / custom_mobile_2, typed directly on the Customer form at creation and
# shown in Quick Entry). This replaces the earlier Contact-based rule:
# the mobile is no longer entered on the Contact, so a Contact linked to
# a Customer is NOT required to have a mobile. The legacy mobile (the
# primary Contact's mobile / Customer.mobile_no) is still honoured as a
# fallback so existing customers keep working, and it still counts for
# uniqueness.
import frappe
from frappe import _

from installations.installations.api.egyptian_mobile import (
    normalize_egyptian_mobile,
    throw_invalid_mobile,
)


def _get_customer_mobiles(customer_name):
    """(mobile_1, mobile_2) for a Customer.

    Prefers the Customer's custom_mobile_1 / custom_mobile_2; falls back
    to the legacy mobile (Customer.mobile_no, fetched from the primary
    Contact) for mobile_1. Returns stripped strings ("" when absent).
    """
    if not customer_name:
        return "", ""
    row = frappe.db.get_value(
        "Customer",
        customer_name,
        ["custom_mobile_1", "custom_mobile_2", "mobile_no", "customer_primary_contact"],
        as_dict=True,
    )
    if not row:
        return "", ""
    m1 = (row.get("custom_mobile_1") or "").strip()
    m2 = (row.get("custom_mobile_2") or "").strip()
    if not m1:
        m1 = (row.get("mobile_no") or "").strip()
        if not m1 and row.get("customer_primary_contact"):
            m1 = (
                frappe.db.get_value(
                    "Contact", row["customer_primary_contact"], "mobile_no"
                )
                or ""
            ).strip()
    return m1, m2


@frappe.whitelist()
def get_customer_mobiles(customer):
    """{"mobile_1", "mobile_2", "primary_contact"} for a Customer.

    Used by the Sales Order / Quotation client scripts to carry the
    mobiles onto the order form.
    """
    m1, m2 = _get_customer_mobiles(customer)
    primary_contact = None
    if customer:
        primary_contact = frappe.db.get_value(
            "Customer", customer, "customer_primary_contact"
        )
    return {"mobile_1": m1, "mobile_2": m2, "primary_contact": primary_contact}


def _mobile_used_by_other_customer(mobile, exclude_customer=None):
    """Return the customer_name of another Customer using this mobile
    (as custom_mobile_1, custom_mobile_2, or the legacy mobile), or None."""
    if not mobile:
        return None
    m = (mobile or "").strip()
    excl = exclude_customer or ""
    # New custom fields: either mobile on any other Customer.
    rows = frappe.db.sql(
        """
        SELECT customer_name
        FROM `tabCustomer`
        WHERE name != %s AND (custom_mobile_1 = %s OR custom_mobile_2 = %s)
        LIMIT 1
        """,
        (excl, m, m),
        as_dict=True,
    )
    if rows:
        return rows[0]["customer_name"]
    # Legacy mobile: another Customer whose primary Contact has it.
    rows = frappe.db.sql(
        """
        SELECT c.customer_name
        FROM `tabCustomer` c
        JOIN `tabContact` ct ON ct.name = c.customer_primary_contact
        WHERE ct.mobile_no = %s AND c.name != %s
        LIMIT 1
        """,
        (m, excl),
        as_dict=True,
    )
    if rows:
        return rows[0]["customer_name"]
    # Legacy mobile stored on the Customer itself.
    row = frappe.db.get_value(
        "Customer",
        {"mobile_no": m, "name": ["!=", excl]},
        ["customer_name"],
        as_dict=True,
    )
    return row["customer_name"] if row else None


def _validate_mobile_format(mobile):
    """Egyptian mobile: 11 digits starting 010/011/012/015; spaces,
    dashes and +20/0020/20 are normalised away (Osama, 2026-12-15).
    Returns the normalised number."""
    normalized = normalize_egyptian_mobile(mobile)
    if normalized is None:
        throw_invalid_mobile((mobile or "").strip())
    return normalized


def _check_mobile_unique(mobile, exclude_customer=None):
    other = _mobile_used_by_other_customer(mobile, exclude_customer=exclude_customer)
    if other:
        frappe.throw(
            _(
                "Mobile number {0} is already used by customer {1}. "
                "Each customer must have a different mobile number."
            ).format((mobile or "").strip(), other),
            title=_("Duplicate mobile number"),
        )


def validate_customer_mobile(doc, method):
    # Normalise first (spaces/dashes/+20 removed) so format and
    # uniqueness checks run on the saved form.
    m1 = _validate_mobile_format(doc.get("custom_mobile_1")) if (doc.get("custom_mobile_1") or "").strip() else ""
    m2 = _validate_mobile_format(doc.get("custom_mobile_2")) if (doc.get("custom_mobile_2") or "").strip() else ""
    doc.set("custom_mobile_1", m1 or None)
    doc.set("custom_mobile_2", m2 or None)

    # Mobile 1 is mandatory on insert AND update: it is a Customer field
    # typed at creation, so there is no chicken-and-egg problem.
    if not m1:
        frappe.throw(
            _(
                "Mobile 1 is required. Please enter the customer's "
                "mobile number."
            ),
            title=_("Mobile 1 required"),
        )

    # Mobile 2 must differ from Mobile 1 on the same Customer.
    if m2 and m2 == m1:
        frappe.throw(
            _("Mobile 2 must be different from Mobile 1."),
            title=_("Duplicate mobile number"),
        )

    # Neither mobile may repeat on any other Customer.
    _check_mobile_unique(m1, exclude_customer=doc.name)
    if m2:
        _check_mobile_unique(m2, exclude_customer=doc.name)


def validate_contact_mobile(doc, method):
    # The mobiles are now entered on the Customer, not on the Contact,
    # so a Contact is NOT required to have a mobile. Only when a mobile
    # IS present do we check its format and that it does not duplicate
    # a Customer's mobile.
    # Normalise primary-mobile rows in the numbers table; landline
    # rows (not marked primary mobile) are left untouched.
    for row in doc.get("phone_nos") or []:
        if row.get("is_primary_mobile_no") and (row.get("phone") or "").strip():
            row.phone = _validate_mobile_format(row.get("phone"))
    mobile = (doc.get("mobile_no") or "").strip()
    if not mobile:
        return
    mobile = _validate_mobile_format(mobile)
    doc.set("mobile_no", mobile)
    linked = [
        link.link_name
        for link in (doc.get("links") or [])
        if link.get("link_doctype") == "Customer" and link.get("link_name")
    ]
    exclude = linked[0] if linked else None
    _check_mobile_unique(mobile, exclude_customer=exclude)
