import frappe
from frappe.model.document import Document


class InstallationWorkOrderCollection(Document):
    """One field collection on a Work Order.

    The technician/driver records the cash (or other payment) taken
    from the customer. Saving the Work Order creates a draft receipt
    Payment Entry for the row (see api/collection_payments) — cash
    posts to the collector's own custody account — and Accounts
    reviews and submits it. The row's Receipt Entry link is the
    voucher that was created.
    """
