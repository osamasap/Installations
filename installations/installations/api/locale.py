import frappe


def apply_locale(context):
    language = (frappe.local.lang or "en").replace("_", "-")
    context.ui_language = language
    context.ui_direction = "rtl" if language.split("-")[0] in {"ar", "fa", "he", "ur"} else "ltr"
