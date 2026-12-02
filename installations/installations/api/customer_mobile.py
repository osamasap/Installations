# Customer mobile number: mandatory and unique.
# (Osama, 2026-12-02)
#
# Data-model note: Customer.mobile_no is a Read Only field fetched from
# the primary Contact (customer_primary_contact.mobile_no), and the
# Contact itself is only linked to the Customer AFTER the Customer exists
# (the Contact's Dynamic Link to the Customer cannot point at a Customer
# that does not exist yet). So "mandatory on creation" cannot mean
# "mandatory on the very first insert" — the Customer is created first,
# then its Contact (with the mobile) is added. The rule is therefore
# enforced where the mobile is actually entered and where the Customer
# is used:
#   * Contact (linked to a Customer): mobile is mandatory, and it must
#     not already belong to another Customer.
#   * Customer: whenever a mobile is present it must be unique; and once
#     the Customer exists (any save after the first), it must have a
#     mobile — so a Customer can never be left without one after setup.
import frappe
from frappe import _


def _mobile_of_contact(contact_name):
    if not contact_name:
        return ""
    return (frappe.db.get_value("Contact", contact_name, "mobile_no") or "").strip()


def _other_customer_with_mobile(mobile, exclude_customer=None):
    """Return the customer_name of another Customer whose primary Contact
    has this mobile, or None."""
    if not mobile:
        return None
    rows = frappe.db.sql(
        """
        SELECT c.customer_name
        FROM `tabCustomer` c
        JOIN `tabContact` ct ON ct.name = c.customer_primary_contact
        WHERE ct.mobile_no = %s AND c.name != %s
        LIMIT 1
        """,
        (mobile, exclude_customer or ""),
        as_dict=True,
    )
    if rows:
        return rows[0]["customer_name"]
    # Fallback: a Customer whose stored mobile_no matches (older record
    # whose fetch did not run).
    row = frappe.db.get_value(
        "Customer",
        {"mobile_no": mobile, "name": ["!=", exclude_customer or ""]},
        ["customer_name"],
        as_dict=True,
    )
    return row["customer_name"] if row else None


def _validate_mobile_format(mobile):
    """Egyptian mobile: exactly 11 digits, starting with 0.
    (Osama, 2026-12-02) — anything shorter, longer, or not starting
    with 0 is rejected and the document is not saved."""
    m = (mobile or "").strip()
    if len(m) != 11 or not m.isdigit() or not m.startswith("0"):
        frappe.throw(
            _(
                "Mobile number {0} is invalid. It must be 11 digits "
                "and start with 0."
            ).format(m),
            title=_("Invalid mobile number"),
        )


def validate_customer_mobile(doc, method):
    mobile = (doc.get("mobile_no") or "").strip()
    # Always resolve from the primary Contact: the fetch_from value may
    # not be populated yet when the Contact was just created inline.
    if doc.get("customer_primary_contact"):
        contact_mobile = _mobile_of_contact(doc.customer_primary_contact)
        if contact_mobile:
            mobile = contact_mobile
            if (doc.get("mobile_no") or "").strip() != mobile:
                doc.set("mobile_no", mobile)

    # Mandatory once the Customer exists (any save after the first).
    # The very first insert is allowed without a mobile so the Contact
    # can be added afterwards (it cannot be linked before the Customer
    # exists).
    if not doc.is_new() and not mobile:
        frappe.throw(
            _(
                "Mobile number is required. Please set a primary contact "
                "with a mobile number for this customer."
            ),
            title=_("Mobile number required"),
        )

    # Format + unique whenever a mobile is present.
    if mobile:
        _validate_mobile_format(mobile)
        other = _other_customer_with_mobile(mobile, exclude_customer=doc.name)
        if other:
            frappe.throw(
                _(
                    "Mobile number {0} is already used by customer {1}. "
                    "Each customer must have a different mobile number."
                ).format(mobile, other),
                title=_("Duplicate mobile number"),
            )


def validate_contact_mobile(doc, method):
    # Only Contacts linked to a Customer (a Contact for a Supplier etc.
    # is not affected).
    linked_customers = [
        link.link_name
        for link in (doc.get("links") or [])
        if link.get("link_doctype") == "Customer" and link.get("link_name")
    ]
    if not linked_customers:
        return

    mobile = (doc.get("mobile_no") or "").strip()
    if not mobile:
        frappe.throw(
            _(
                "Mobile number is required. Please enter a mobile number "
                "for this contact."
            ),
            title=_("Mobile number required"),
        )
    _validate_mobile_format(mobile)
    other = _other_customer_with_mobile(mobile, exclude_customer=linked_customers[0])
    if other:
        frappe.throw(
            _(
                "Mobile number {0} is already used by customer {1}. "
                "Each customer must have a different mobile number."
            ).format(mobile, other),
            title=_("Duplicate mobile number"),
        )
