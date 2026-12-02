"""What installing, migrating and uninstalling the app set up in ERPNext (REQ-001-PRS-NF003).

The custom fields carry the app's module, so that uninstalling removes them with the app's
DocTypes; the protection of attachments carries none and stays.
"""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.custom.doctype.property_setter.property_setter import make_property_setter

from haflinger_saddle import code_lists, kept

INVOICES = ("Sales Invoice", "Purchase Invoice")
MODULE = "Haflinger Saddle"

CUSTOM_FIELDS = {
    INVOICES: [
        {
            # A tab of its own: Frappe places a new tab just before the next one, here before
            # Connections, where a new section would go to the end of the form.
            "fieldname": "haflinger_e_invoice_tab",
            "fieldtype": "Tab Break",
            "label": "E-Invoice",
            "insert_after": "remarks",
            "depends_on": f"eval:(doc.{kept.TABLE} || []).length",
            "module": MODULE,
        },
        {
            # REQ-001-PRS-F007: read-only in the form, not taken over by a copy or amendment.
            "fieldname": kept.TABLE,
            "fieldtype": "Table",
            "label": "Kept e-invoices",
            "options": kept.ROW,
            "insert_after": "haflinger_e_invoice_tab",
            "read_only": 1,
            "no_copy": 1,
            "print_hide": 1,
            "module": MODULE,
        },
    ]
}


def protect_attachments() -> None:
    """REQ-001-PRS-F006: Frappe's "Protect Attached Files" on the invoices, at install only, so
    that an administrator who switches it off in Customize Form keeps it off."""
    for doctype in INVOICES:
        make_property_setter(doctype, None, "protect_attached_files", 1, "Check", for_doctype=True)


def after_install() -> None:
    protect_attachments()
    create_custom_fields(CUSTOM_FIELDS)
    code_lists.after_install()


def after_migrate() -> None:
    """The custom fields as the app defines them now."""
    create_custom_fields(CUSTOM_FIELDS)
