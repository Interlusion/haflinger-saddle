"""What installing, migrating and uninstalling the app set up in ERPNext (REQ-001-PRS-NF003).

The custom fields carry the app's module, so that uninstalling removes them with the app's
DocTypes; the protection of attachments carries none and stays, as does the index on the
File's hash. The default e-invoice profile is None until the administrator chooses another
(REQ-002-PRS-F001).
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.custom.doctype.property_setter.property_setter import make_property_setter

from haflinger_saddle import code_lists, invoice_fields, kept
from haflinger_saddle.texts import N_

INVOICES = ("Sales Invoice", "Purchase Invoice")
MODULE = "Haflinger Saddle"

CUSTOM_FIELDS = {
    INVOICES: [
        {
            # A tab of its own: Frappe places a new tab just before the next one, here before
            # Connections, where a new section would go to the end of the form.
            "fieldname": "haflinger_e_invoice_tab",
            "fieldtype": "Tab Break",
            "label": N_("E-Invoice"),
            "insert_after": "remarks",
            "depends_on": f"eval:(doc.{kept.TABLE} || []).length",
            "module": MODULE,
        },
        {
            # REQ-001-PRS-F007: read-only in the form, not taken over by a copy or amendment.
            "fieldname": kept.TABLE,
            "fieldtype": "Table",
            "label": N_("Kept e-invoices"),
            "options": kept.ROW,
            "insert_after": "haflinger_e_invoice_tab",
            "read_only": 1,
            "no_copy": 1,
            "print_hide": 1,
            "module": MODULE,
        },
    ],
    # REQ-003-PRS-F022: the reviewer's tick, and who set it when, which the app alone records;
    # shown on a purchase invoice made from an intake.
    "Purchase Invoice": [
        {
            "fieldname": "haflinger_findings_checked",
            "fieldtype": "Check",
            "label": N_("Findings checked"),
            "description": N_(
                "Tick once you have reviewed the e-invoice's findings on its intake; a purchase "
                "invoice whose e-invoice has a blocking finding is submitted only then."
            ),
            "insert_after": kept.TABLE,
            "depends_on": "eval:doc.__onload && doc.__onload.haflinger_intake",
            "no_copy": 1,
            "print_hide": 1,
            "module": MODULE,
        },
        {
            "fieldname": "haflinger_findings_checked_by",
            "fieldtype": "Link",
            "options": "User",
            "label": N_("Findings checked by"),
            "insert_after": "haflinger_findings_checked",
            "depends_on": "haflinger_findings_checked",
            "read_only": 1,
            "no_copy": 1,
            "print_hide": 1,
            "module": MODULE,
        },
        {
            "fieldname": "haflinger_findings_checked_on",
            "fieldtype": "Datetime",
            "label": N_("Findings checked on"),
            "insert_after": "haflinger_findings_checked_by",
            "depends_on": "haflinger_findings_checked",
            "read_only": 1,
            "no_copy": 1,
            "print_hide": 1,
            "module": MODULE,
        },
    ],
    # REQ-003-PRS-F015: ERPNext's purchase invoice line has no field for the supplier's part
    # number (BT-155), nor for the supplier's delivery note (BG-X-83), as its own links one of
    # ERPNext's records.
    "Purchase Invoice Item": [
        {
            "fieldname": "haflinger_supplier_part_no",
            "fieldtype": "Data",
            "label": "Supplier Part No",
            "insert_after": "item_name",
            "module": MODULE,
        },
        {
            "fieldname": "haflinger_delivery_note",
            "fieldtype": "Data",
            "label": N_("Supplier's delivery note"),
            "insert_after": "haflinger_supplier_part_no",
            "module": MODULE,
        },
        {
            "fieldname": "haflinger_delivery_note_date",
            "fieldtype": "Date",
            "label": N_("Supplier's delivery note date"),
            "insert_after": "haflinger_delivery_note",
            "module": MODULE,
        },
    ],
}


def custom_fields() -> dict:
    """The app's custom fields, each with its module: the kept e-invoices, the reviewer's tick
    (REQ-003-PRS-F022), the supplier's part number and delivery note with its date on a purchase
    invoice line (REQ-003-PRS-F015) and the fields of REQ-002
    (`haflinger_saddle.invoice_fields`)."""
    return {
        **CUSTOM_FIELDS,
        **{
            doctype: [{**field, "module": MODULE} for field in fields]
            for doctype, fields in invoice_fields.CUSTOM_FIELDS.items()
        },
    }


def _default_profile() -> None:
    """None, where no default e-invoice profile is set yet."""
    if not frappe.db.get_single_value(invoice_fields.SETTINGS, invoice_fields.DEFAULT_PROFILE):
        frappe.db.set_single_value(
            invoice_fields.SETTINGS, invoice_fields.DEFAULT_PROFILE, invoice_fields.NO_E_INVOICE
        )


def protect_attachments() -> None:
    """REQ-001-PRS-F006: Frappe's "Protect Attached Files" on the invoices, at install only, so
    that an administrator who switches it off in Customize Form keeps it off."""
    for doctype in INVOICES:
        make_property_setter(doctype, None, "protect_attached_files", 1, "Check", for_doctype=True)


def index_file_hashes() -> None:
    """An index on the hash of the site's Files, by which Frappe looks for a File's bytes each
    time the app stores or deletes a file, and the app for the Files of a hash a File takes
    (`haflinger_saddle.intake.refuse_file_moving`); added again after each migrate, which may
    drop an index the File's DocType doesn't name."""
    frappe.db.add_index("File", ["content_hash"])


def after_install() -> None:
    protect_attachments()
    index_file_hashes()
    create_custom_fields(custom_fields())
    _default_profile()
    code_lists.after_install()


def before_uninstall() -> None:
    """The app's scheduled tasks, which Frappe's uninstall leaves, to fail at each run
    (REQ-001-PRS-NF003)."""
    filters = {"method": ["like", "haflinger_saddle.%"]}
    for name in frappe.get_all("Scheduled Job Type", filters=filters, pluck="name"):
        # As Frappe deletes one, with its logs.
        frappe.delete_doc("Scheduled Job Type", name, ignore_permissions=True)


def after_migrate() -> None:
    """The custom fields an install lacks, and the default profile of an install that has none
    yet. A field there already keeps what an administrator changed of it in Customize Form; a
    change of the app's own to a field comes as a patch."""
    create_custom_fields(custom_fields(), update=False)
    _default_profile()
    index_file_hashes()
