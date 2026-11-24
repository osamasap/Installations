import frappe


def get_context(context):
    frappe.redirect("/installations/schedule?view=calendar")
