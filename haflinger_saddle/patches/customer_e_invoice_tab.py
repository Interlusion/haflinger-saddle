"""The customer's e-invoice fields moved from a section, which ERPNext's form shows on its Items
tab, to a tab of their own (REQ-002-PRS-F001). Migrating doesn't change a custom field that exists
(`haflinger_saddle.install.after_migrate`), so the section goes, the tab comes, and the profile
follows the tab, where it still follows the section."""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from haflinger_saddle import install, invoice_fields

_SECTION = "Customer-haflinger_e_invoicing_section"


def execute() -> None:
    tab = next(
        field
        for field in install.custom_fields()["Customer"]
        if field["fieldname"] == invoice_fields.CUSTOMER_TAB
    )
    create_custom_fields({"Customer": [tab]}, update=False)
    profile = f"Customer-{invoice_fields.PROFILE}"
    if (
        frappe.db.get_value("Custom Field", profile, "insert_after")
        == "haflinger_e_invoicing_section"
    ):
        frappe.db.set_value("Custom Field", profile, "insert_after", invoice_fields.CUSTOMER_TAB)
    if frappe.db.exists("Custom Field", _SECTION):
        frappe.delete_doc("Custom Field", _SECTION, ignore_permissions=True)
    frappe.clear_cache(doctype="Customer")
