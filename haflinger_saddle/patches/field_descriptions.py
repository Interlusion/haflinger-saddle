"""The current descriptions of the app's fields on the customer and the invoices, given to the
fields of a site installed before, where the field still has one the app gave it earlier, so
that one an administrator wrote is kept. Migrating doesn't change a custom field that exists
(`haflinger_saddle.install.after_migrate`); a changed description adds the one it replaces to
`_EARLIER` and a date to this patch's line in patches.txt, so that the patch runs again."""

import frappe

from haflinger_saddle import install

# The descriptions the app gave a field earlier; a field not named here had none, as version
# 0.1.0 gave one only to the customer's profile.
_EARLIER = {
    ("Customer", "haflinger_e_invoice_profile"): (
        "The e-invoice this customer accepts. Empty: None for an individual, else the default in "
        "Haflinger Saddle Settings.",
    ),
    # Before a return or a debit note took the delivery date of its invoice (REQ-002-PRS-F008).
    ("Sales Invoice", "haflinger_delivery_date"): (
        "",
        "The date of supply the e-invoice states. Until you change it, the latest posting date of "
        "the delivery notes the lines come from, else the posting date.",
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
                if stored in _EARLIER.get((doctype, field["fieldname"]), ("",)):
                    frappe.db.set_value("Custom Field", name, "description", description)
                    frappe.clear_cache(doctype=doctype)
