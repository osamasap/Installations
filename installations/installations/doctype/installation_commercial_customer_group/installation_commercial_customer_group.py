from frappe.model.document import Document


class InstallationCommercialCustomerGroup(Document):
    """A customer group the administrator marked as commercial.

    Selected on the Company; code never guesses commercial customers from
    a group name.
    """
