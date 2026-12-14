"""The kept e-invoice of a sales invoice handed out (REQ-002-PRS-F007, REQ-002-PRS-F015).

A submitted or cancelled invoice's kept e-invoice is downloaded as kept, through
`kept.hand_out`, which reports a file changed or gone; it isn't made again. As the form loads a
submitted invoice with a kept e-invoice, it asks what ERPNext's e-mail dialog selects: the kept
e-invoice, checked through `kept.hand_out` and left out where it is gone, and the newly printed
PDF, which isn't kept, only beside the XML of an EN 16931 invoice whose ZUGFeRD PDF couldn't be
made, as its customer expects a readable invoice. The form script makes the dialog select it.
Frappe e-mails a copy of the file it writes for the e-mail, under a name of its own; the copy is
given the kept e-invoice's name again.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import escape_html

from haflinger_saddle import invoice_fields, kept


def _kept(doc: Document):
    """The invoice's kept e-invoice: the row of the last one kept, or None."""
    rows = doc.get(kept.TABLE)
    return rows[-1] if rows else None


@frappe.whitelist(methods=["GET"])
def download(name: str) -> None:
    """Hand out the sales invoice's kept e-invoice as a download, as kept."""
    doc = frappe.get_doc("Sales Invoice", name)
    doc.check_permission("read")
    row = _kept(doc) if doc.docstatus in (1, 2) else None
    if row is None:
        frappe.throw(_("{0} has no kept e-invoice").format(escape_html(doc.name)))
    content = kept.hand_out(doc, row.file)
    if content is None:
        # Reported on the invoice by `hand_out`; an error would roll the report back.
        frappe.respond_as_web_page(
            _("Kept e-invoice missing"),
            _("The kept e-invoice of {0} is missing; the invoice says more.").format(
                escape_html(doc.name)
            ),
            http_status_code=404,
            indicator_color="red",
        )
        return
    frappe.local.response.filename = frappe.db.get_value("File", row.file, "file_name")
    frappe.local.response.filecontent = content
    frappe.local.response.type = "download"


@frappe.whitelist()
def email_selection(name: str) -> dict[str, object] | None:
    """What the e-mail dialog of the sales invoice selects: its kept e-invoice, checked as it
    is handed out, as `file`, and whether to select the newly printed PDF, `attach_print`; None
    where a submitted invoice has none, or it is gone."""
    doc = frappe.get_doc("Sales Invoice", name)
    doc.check_permission("read")
    row = _kept(doc) if doc.docstatus == 1 else None
    if row is None or (content := kept.hand_out(doc, row.file)) is None:
        return None
    without_pdf = doc.get(invoice_fields.PROFILE) == "EN 16931" and not content.startswith(b"%PDF")
    return {"file": row.file, "attach_print": without_pdf}


def name_copy(doc: Document, method: str | None = None) -> None:
    """A file e-mailed from a sales invoice that has the bytes of its kept e-invoice takes the
    kept e-invoice's name, which Frappe gave a suffix as it wrote the copy."""
    if doc.attached_to_doctype != "Communication" or not doc.attached_to_name:
        return
    reference = frappe.db.get_value(
        "Communication", doc.attached_to_name, ["reference_doctype", "reference_name"]
    )
    if not reference or reference[0] != "Sales Invoice":
        return
    rows = frappe.get_all(
        kept.ROW,
        filters={"parenttype": "Sales Invoice", "parent": reference[1]},
        fields=["file", "sha256"],
    )
    if not rows:
        return
    try:
        # Read from disk: the doc being inserted holds a text file's content decoded, as text.
        sha256 = kept.sha256(frappe.get_doc("File", doc.name).get_content(encodings=()))
    except OSError:
        return
    for row in rows:
        if row.sha256 == sha256:
            name = frappe.db.get_value("File", row.file, "file_name")
            if name and name != doc.file_name:
                doc.db_set("file_name", name, update_modified=False)
            return
