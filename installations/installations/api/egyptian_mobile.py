# Egyptian mobile numbers everywhere (Osama, 2026-12-15).
#
# Every MOBILE number in the system must be an Egyptian mobile:
# 11 digits starting with 010, 011, 012 or 015. Spaces, dashes and
# parentheses are stripped automatically and only the number is saved;
# the international forms +20 / 0020 / 20 are accepted and normalised
# to the 11-digit local form. Landline (phone) fields are NOT touched.
#
# Server validation is authoritative (doc_events validate); the client
# script public/js/egyptian_mobile.js formats on blur as a convenience.
import re

import frappe
from frappe import _

MOBILE_PREFIXES = ("010", "011", "012", "015")

# DocType -> mobile fields validated/normalised on save. Landline
# fields (phone, contact_phone, emergency_phone_number, ...) are
# deliberately absent. Customer custom_mobile_1/2 and Contact are
# handled in customer_mobile.py (mandatory/uniqueness rules there),
# using the same normaliser below.
MOBILE_FIELDS = {
    "Supplier": ["mobile_no"],
    "Employee": ["cell_number"],
    "Driver": ["cell_number"],
    "Lead": ["mobile_no"],
    "Prospect Lead": ["mobile_no"],
    "User": ["mobile_no"],
    "Warehouse": ["mobile_no"],
    "Opportunity": ["contact_mobile"],
    "Installation Work Order": ["customer_phone", "customer_phone_2"],
}

_SEPARATORS = re.compile(r"[\s\-().]+")


def normalize_egyptian_mobile(value):
    """Return the 11-digit local form, "" for empty, or None if invalid."""
    if value is None:
        return ""
    raw = _SEPARATORS.sub("", str(value).strip())
    if not raw:
        return ""
    if raw.startswith("+20"):
        raw = "0" + raw[3:]
    elif raw.startswith("0020"):
        raw = "0" + raw[4:]
    elif raw.startswith("20") and len(raw) == 12:
        raw = "0" + raw[2:]
    if len(raw) == 11 and raw.isdigit() and raw[:3] in MOBILE_PREFIXES:
        return raw
    return None


def throw_invalid_mobile(value):
    frappe.throw(
        _(
            "Mobile number {0} is invalid. Enter an Egyptian mobile: "
            "11 digits starting with 010, 011, 012 or 015 "
            "(for example 01012345678)."
        ).format(value),
        title=_("Invalid mobile number"),
    )


def normalize_mobile_field(doc, fieldname):
    """Normalise doc[fieldname] in place; throw if present but invalid.
    Empty stays empty (required-ness is the field's own rule)."""
    value = doc.get(fieldname)
    if value is None or str(value).strip() == "":
        return ""
    normalized = normalize_egyptian_mobile(value)
    if normalized is None:
        throw_invalid_mobile(str(value).strip())
    if normalized != value:
        doc.set(fieldname, normalized)
    return normalized


def validate_doc_mobiles(doc, method=None):
    """doc_events validate handler for MOBILE_FIELDS doctypes."""
    for fieldname in MOBILE_FIELDS.get(doc.doctype, []):
        if doc.meta.has_field(fieldname):
            normalize_mobile_field(doc, fieldname)
