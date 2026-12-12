import csv
import os
import re

import frappe


def _translations_path(language):
    """Absolute path of the app's translation CSV for `language`.

    The CSV lives next to this module (api/ and translations/ are siblings
    under the live installations package), so it is resolved relative to
    this file rather than trusting any caller-supplied path.
    """
    base = os.path.join(os.path.dirname(__file__), "..", "translations")
    return os.path.normpath(os.path.join(base, language + ".csv"))


@frappe.whitelist()
def get_translations(language=None):
    """Return the Installations app's translation map for `language`.

    Read-only. The Studio Work Order page calls this once on load and
    applies the Arabic at render time (overlay): the page keeps English
    source strings and never bakes Arabic into its definition, so an
    ar.csv change takes effect without rebuilding the page.

    Returns {source: translation}. A source with no translation is simply
    absent; the caller falls back to the English source string.
    """
    lang = (language or frappe.local.lang or "ar").strip()
    # Only a plain language code is accepted (no path traversal).
    if not re.match(r"^[a-z]{2}(-[A-Z]{2})?$", lang):
        lang = "ar"
    path = _translations_path(lang)
    translations = {}
    if not os.path.exists(path):
        return translations
    with open(path, encoding="utf-8") as f:
        for row in csv.reader(f):
            if len(row) >= 2 and row[0] and row[1]:
                translations[row[0]] = row[1]
    return translations
