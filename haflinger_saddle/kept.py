"""The e-invoice kept with its document (REQ-001-PRS-F005, REQ-001-PRS-F006,
REQ-001-PRS-F007).

Every e-invoice the app hands out or receives is attached to its sales or purchase invoice as a
new private file, byte for byte; Frappe gives a file whose name is taken a name of its own, so
nothing kept is overwritten. Its SHA-256 is recorded in a row of the invoice's kept e-invoices,
a table no one edits in the form and that a new invoice, a copy or an amendment too, starts
without; an amendment also drops the files Frappe copies from the invoice it amends. Once the
invoice is submitted, Frappe's "Protect Attached Files", switched on at install
(`haflinger_saddle.install`), keeps the file from being deleted; the file is read through the
invoice's permissions alone. When the app hands a kept e-invoice out, it compares its bytes with
the SHA-256 recorded and reports on the invoice a difference, or a file gone.
"""

import hashlib
import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import escape_html

# The invoice's table of kept e-invoices, and its rows.
TABLE = "haflinger_kept_e_invoices"
ROW = "Kept E-Invoice"
# The hash `write_own` gives a File: the SHA-256 of its bytes with its name.
_OWN_HASH = re.compile(r"[0-9a-f]{64}-(.+)", re.DOTALL)


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def hash_owner(content_hash: str | None) -> str | None:
    """The name of the File whose own hash this is, as `write_own` gives it; None for another
    hash, as Frappe's MD5 of a File's bytes."""
    own = _OWN_HASH.fullmatch(content_hash or "")
    return own[1] if own else None


def start_empty(doc: Document, method: str | None = None) -> None:
    """A new invoice has no kept e-invoice: a copy or an amendment takes over none of the one it
    was made from, as Frappe's copy and the form's Amend copy the table."""
    doc.set(TABLE, [])


def unchanged_rows(doc: Document, method: str | None = None) -> None:
    """Frappe's `validate` of an invoice: a save changes or drops no row of its kept e-invoices,
    which the app alone records, as `keep` writes them without saving the invoice; refused
    where it does (REQ-001-PRS-F007). A new invoice starts without (`start_empty`)."""
    if doc.is_new():
        return
    stored = frappe.get_all(
        ROW,
        filters={"parenttype": doc.doctype, "parent": doc.name, "parentfield": TABLE},
        fields=["file", "file_url", "sha256"],
        order_by="idx",
    )
    sent = [(row.file, row.file_url, row.sha256) for row in doc.get(TABLE) or []]
    if [(row.file, row.file_url, row.sha256) for row in stored] != sent:
        frappe.throw(_("The app alone records the {0}").format(_("Kept e-invoices")))


def refuse_rename(doc: Document, method: str | None = None, *args: object) -> None:
    """Frappe's `before_rename` of an invoice: one that keeps an e-invoice keeps its name, the
    invoice number the e-invoice states (REQ-001-PRS-F006)."""
    if doc.get(TABLE):
        frappe.throw(_("An invoice that keeps an e-invoice keeps its name."))


def drop_copies(doc: Document, method: str | None = None) -> None:
    """An amendment has none of the kept e-invoices of the invoice it amends. Frappe's insert
    copies every attachment of that invoice to it, after `after_insert`, each as a new file of
    the same bytes; those whose SHA-256 is one the invoice amended recorded go again, each with
    its own file, while the kept ones stay with the invoice amended."""
    if not (doc.flags.in_insert and doc.get("amended_from")):
        return
    recorded = set(
        frappe.get_all(
            ROW,
            filters={"parenttype": doc.doctype, "parent": doc.amended_from, "parentfield": TABLE},
            pluck="sha256",
        )
    )
    if not recorded:
        return
    copies = frappe.get_all(
        "File",
        filters={
            "attached_to_doctype": doc.doctype,
            "attached_to_name": doc.name,
            "is_private": 1,
            "is_folder": 0,
        },
        pluck="name",
    )
    for name in copies:
        try:
            content = frappe.get_doc("File", name).get_content(encodings=())
        except OSError:
            continue
        if sha256(content) in recorded:
            frappe.delete_doc("File", name, ignore_permissions=True)


def keep(
    doc: Document, content: bytes, file_name: str, *, written: list[Document] | None = None
) -> Document:
    """Attach the e-invoice to the document as a new private file, byte for byte, and record
    its SHA-256 on the document. The File, added to `written` as soon as it is on disk."""
    file = write_own(
        {
            "file_name": file_name,
            "is_private": 1,
            "attached_to_doctype": doc.doctype,
            "attached_to_name": doc.name,
        },
        content,
        written=written,
    )
    # The row alone, also on a submitted document, without saving the document again.
    row = doc.append(
        TABLE, {"file": file.name, "file_url": file.file_url, "sha256": sha256(content)}
    )
    row.docstatus = doc.docstatus
    row.db_insert()
    # A form opened before is then out of date and isn't saved over the row.
    doc.update_modified()
    return file


def write_own(
    values: dict[str, object],
    content: bytes,
    *,
    ignore_permissions: bool = False,
    written: list[Document] | None = None,
) -> Document:
    """A new File of the values holding `content` in a file of its own, under its own name,
    whose hash is the SHA-256 of the bytes with its name, and whose owner is the Administrator,
    so that it is read through the document it is attached to alone; added to `written` once it
    is inserted, for a rollback to a savepoint, which leaves it on disk, to remove."""
    file = frappe.get_doc({"doctype": "File", **values, "content": content})
    # Frappe takes files with the same `content_hash`, an MD5, for one: it points a new record
    # at the file already there, under that file's name, and moves every such record when one is
    # made public, and deletes a file from disk only where no other record has its hash. So the
    # bytes are written first to a file of their own, under the name Frappe would give them,
    # inserting takes that file as it is, and the record's hash is their SHA-256 with the
    # record's name, which no other file's hash is, the app's copies of the same bytes neither.
    file.set_file_name()
    # As inserting would: so that writing checks a PDF for JavaScript and refuses one with it.
    file.set_file_type()
    file.flags.new_file = True  # nothing on disk yet to read first
    file.save_file(content=content, ignore_existing_file_check=True)
    file.flags.copy_from_existing_file = True
    try:
        file.insert(ignore_permissions=ignore_permissions)
    except BaseException:
        # The bytes written above, a file of their own, go where the record isn't made; Frappe's
        # own rollback keeps them, as another file has their MD5 until the SHA-256 replaces it.
        file.delete_file_data_content()
        raise
    if written is not None:
        written.append(file)
    own_hash = f"{sha256(content)}-{file.name}"
    file.db_set({"content_hash": own_hash, "owner": "Administrator"}, update_modified=False)
    # Removed again where the transaction is rolled back, as Frappe does with a file it writes.
    frappe.db.after_rollback.add(file.on_rollback)
    return file


def unchanged(doc: Document) -> list[str]:
    """What keeps the document from being submitted with its kept e-invoices: none kept, one
    gone or attached elsewhere, or one whose bytes no longer have the SHA-256 recorded
    (REQ-003-PRS-F023). Empty where nothing does."""
    rows = doc.get(TABLE) or []
    if not rows:
        return [_("{0} has no kept e-invoice").format(doc.name)]
    problems: list[str] = []
    for row in rows:
        shown = escape_html(row.file_url or row.file)
        file, content = _read(row.file)
        if file is None or content is None:
            problems.append(_('The kept e-invoice "{0}" is missing').format(shown))
            continue
        attached = (file.attached_to_doctype, file.attached_to_name) == (doc.doctype, doc.name)
        if not attached or sha256(content) != row.sha256:
            problems.append(
                _('The kept e-invoice "{0}" has changed since it was kept').format(shown)
            )
    return problems


def hand_out(doc: Document, file: str) -> bytes | None:
    """The bytes of a kept e-invoice of the document, to hand out. Where they no longer have
    the SHA-256 recorded when it was kept, that is reported on the document; where they are
    gone, that is reported too, and there is nothing to hand out: `None`."""
    row = next((row for row in doc.get(TABLE) if row.file == file), None)
    if row is None:
        frappe.throw(_("{0} is no kept e-invoice of {1}").format(escape_html(file), doc.name))
    kept, content = _read(file)
    if kept is None or content is None:
        _report(
            doc,
            _('The kept e-invoice "{0}" ({1}) of {2} is missing; its SHA-256 was {3}.').format(
                escape_html(row.file_url), row.file, doc.name, row.sha256
            ),
            title=_("Kept e-invoice missing"),
            keys=(row.file, row.sha256),
        )
        return None
    actual = sha256(content)
    if actual != row.sha256:
        _report(
            doc,
            _(
                'The kept e-invoice "{0}" has changed since it was kept: its SHA-256 was {1} '
                "and is now {2}."
            ).format(escape_html(kept.file_name), row.sha256, actual),
            title=_("Kept e-invoice changed"),
            keys=(row.sha256, actual),
        )
    return content


def _read(name: str) -> tuple[Document | None, bytes | None]:
    """The File and its bytes, each `None` where it is gone, without the message Frappe shows
    for a record that doesn't exist."""
    try:
        file = frappe.get_doc("File", name)
    except frappe.DoesNotExistError:
        frappe.clear_last_message()
        return None, None
    try:
        return file, file.get_content(encodings=())
    except OSError:
        return file, None


def _report(doc: Document, report: str, *, title: str, keys: tuple[str, ...]) -> None:
    """Show the report, and add it to the document once: where no report there holds all the
    keys yet. The keys are names and checksums, which Frappe's cleaning of a comment's HTML and
    the user's language leave as they are, unlike the report's text."""
    comments = frappe.get_all(
        "Comment",
        filters={
            "reference_doctype": doc.doctype,
            "reference_name": doc.name,
            "comment_type": "Info",
        },
        pluck="content",
    )
    if not any(all(key in comment for key in keys) for comment in comments):
        doc.add_comment("Info", report)
        # The report stays even where the request changes nothing else, as a download.
        frappe.local.flags.commit = True
    frappe.msgprint(report, title=title, indicator="red")
