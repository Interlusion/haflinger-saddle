"""The descriptions the app's fields on the customer and the invoices gained after version
0.1.0, given to the fields of a site installed before, where the field still has the one the app
gave it then, so that one an administrator wrote is kept. Migrating doesn't change a custom
field that exists (`haflinger_saddle.install.after_migrate`)."""

import frappe

from haflinger_saddle import install

# The descriptions version 0.1.0 gave: none, but on the customer's profile.
_EARLIER = {
    ("Customer", "haflinger_e_invoice_profile"): (
        "The e-invoice this customer accepts. Empty: None for an individual, else the default in "
        "Haflinger Saddle Settings."
    ),
}


def execute() -> None:
    for doctypes, fields in install.custom_fields().items():
        for doctype in doctypes if isinstance(doctypes, tuple) else (doctypes,):
            for field in fields:
                description = field.get("description")
                name = f"{doctype}-{field['fieldname']}"
                if not description or not frappe.db.exists("Custom Field", name):
                    continue
                stored = frappe.db.get_value("Custom Field", name, "description") or ""
                if stored == _EARLIER.get((doctype, field["fieldname"]), ""):
                    frappe.db.set_value("Custom Field", name, "description", description)
                    frappe.clear_cache(doctype=doctype)
