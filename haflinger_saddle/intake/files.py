"""The intake's files: their names, the files an e-invoice holds, kept, the files on disk only the
app moves or deletes, and their download (REQ-003-PRS-F006, REQ-003-PRS-F009).
"""

import os
import posixpath
import re
from urllib.parse import quote, unquote, urlencode

import frappe
from frappe import _
from frappe.core.doctype.file.utils import get_content_hash
from frappe.model.document import Document
from frappe.utils import escape_html
from rq.timeouts import BaseTimeoutException

from haflinger_saddle import kept, reading
from haflinger_saddle.database import of_the_database
from haflinger_saddle.intake.common import DOCTYPE, _remove, _shown, _text
from haflinger_saddle.intake.reasons import E_INVOICE

# What a held file's name may keep (REQ-003-PRS-F009); anything else becomes `_`. Its longest
# name, and the longest extension it keeps of a longer one.
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]")
_NAME = 100
_EXTENSION = 10
_DOWNLOAD = "/api/method/haflinger_saddle.intake.download"
# What Frappe takes for markup or a folder in a received file's name, which it then can't read
# again, and control characters, as a line break, which break its download: replaced by `_` in
# the name the file is stored under; the intake shows the name as sent.
_MANGLED = re.compile(r"[<>/\\\x00-\x1f\x7f]")
_PDF = ".pdf"
# What Frappe refuses in a record's name.
_UNNAMEABLE = re.compile(r"[<>]")
# Control characters, which a header can't carry.
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
# The hash Frappe gives a File: the MD5 of its bytes, which no file the app holds has.
_FRAPPES_HASH = re.compile(r"[0-9a-f]{32}")
# The extensions of received, held and kept files that Frappe's own links send as downloads or
# show as a PDF, an image or text; any other name gets `.bin` added (REQ-003-PRS-F009).
_BIN = ".bin"
# A File's name holds 140 characters, of which Frappe takes 6 where the name is taken.
_FILE_NAME = 134
_SAFE_EXTENSIONS = frozenset(
    {
        ".pdf",
        ".xml",
        ".png",
        ".jpg",
        ".jpeg",
        ".csv",
        ".txt",
        ".xlsx",
        ".ods",
        ".docx",
        ".odt",
        _BIN,
    }
)
# The most held files kept, and findings listed per list (REQ-003-PRS-F009, REQ-003-PRS-F006).
_HELD_FILES = 100


def _add_file(
    doc: Document, file_name: str, content: bytes, *, written: list[Document] | None = None
) -> None:
    """A received file, kept as a private file of the intake, as its row; added to `written`
    once inserted."""
    # Frappe takes a File without content for one stored already under its name.
    if not content:
        frappe.throw(_("{0} is empty.").format(escape_html(file_name)))
    name = safe_name(_MANGLED.sub("_", file_name))
    file = _own_file_of(doc, name, content, written=written)
    doc.append("files", {"file": file.name, "file_name": _shown(file_name)})


def safe_name(name: str) -> str:
    """The name a received, held or kept file is stored under: as given where its extension is
    one Frappe's links send as a download or show harmlessly, else with `.bin` added
    (REQ-003-PRS-F009); cut, before its extension, so that Frappe can add to a name taken."""
    if os.path.splitext(name)[1].lower() not in _SAFE_EXTENSIONS:
        name += _BIN
    if len(name) > _FILE_NAME:
        stem, extension = os.path.splitext(name)
        name = stem[: _FILE_NAME - len(extension)] + extension
    return name


def _own_file_of(
    doc: Document, file_name: str, content: bytes, *, written: list[Document] | None = None
) -> Document:
    """A private file of the intake, under its own name even where Frappe holds the bytes
    already, as with an e-mail's attachment (REQ-003-PRS-F009); and owned by no user who made it,
    as Frappe lets a file's owner download it, whatever the intake allows (REQ-003-PRS-NF001).
    Added to `written` once inserted."""
    values: dict[str, object] = {
        "file_name": file_name,
        "attached_to_doctype": DOCTYPE,
        "attached_to_name": doc.name,
        "is_private": 1,
    }
    return kept.write_own(values, content, ignore_permissions=True, written=written)


def _clear(doc: Document) -> list[str]:
    """What was read and found taken off the intake; the files the e-invoice held, of those
    that are the intake's own, to be deleted once the intake is saved without them: Frappe
    removes a deleted file from disk at the commit, even where a rollback to a savepoint kept it
    (REQ-003-PRS-F009)."""
    doc.seller_name = doc.invoice_number = doc.invoice_date = doc.read_values = None
    doc.company_reason = doc.supplier_reason = doc.draft_reason = doc.draft_warnings = None
    doc.earlier_doctype = doc.earlier = doc.e_invoice_sha256 = None
    doc.differ = 0
    doc.flags.from_reading = True
    doc.set("findings", [])
    names = [row.file for row in doc.held_files if row.file]
    doc.set("held_files", [])
    if not names:
        return []
    return frappe.get_all(
        "File",
        filters={
            "attached_to_doctype": DOCTYPE,
            "attached_to_name": doc.name,
            "name": ["in", names],
        },
        pluck="name",
    )


def _delete(files: list[str]) -> None:
    """The intake's files deleted by the app, these alone (REQ-003-PRS-NF002)."""
    earlier = frappe.flags.haflinger_deletes_files
    frappe.flags.haflinger_deletes_files = set(files) | set(earlier or ())
    try:
        for name in files:
            frappe.delete_doc("File", name, ignore_permissions=True, delete_permanently=True)
    finally:
        frappe.flags.haflinger_deletes_files = earlier


def _held_by(name: str, *, moving: bool = False) -> str | None:
    """Why the File may only go with its record: it is a file the rows of an intake name, or
    the kept e-invoice of a draft invoice, or, where it is `moving`, of any invoice
    (REQ-003-PRS-NF002, REQ-001-PRS-F006). Found by its rows, wherever the File says it is
    attached; a record deleted takes its rows first."""
    for table in ("E-Invoice Intake File", "E-Invoice Intake Held File"):
        if frappe.db.exists(table, {"file": name, "parenttype": DOCTYPE}):
            return _(
                "A file of an intake is deleted only with the intake, and stays attached to it."
            )
    if frappe.db.exists(kept.ROW, {"file": name, "docstatus": 0}):
        return _(
            "A kept e-invoice of a draft is deleted only with the draft, and stays attached to it."
        )
    if moving and frappe.db.exists(kept.ROW, {"file": name}):
        return _("A kept e-invoice stays attached to its document, private, with its file.")
    return None


def holds_file_on_disk(url: str, other_than: str | None = None) -> bool:
    """Whether the file on disk at `url` is that of an intake's file or a kept e-invoice, other
    than the File `other_than`. Such a file is the only File of its file on disk, apart from one
    Frappe just pointed at it, so a few Files of the URL tell, however many share it, as a logo
    in every e-mail's signature. A file whose hash the upgrade couldn't make its own
    (`patches.own_file_hashes`) isn't recognized."""
    files = frappe.db.sql(
        "select name, content_hash from `tabFile` where file_url = %s and name != %s limit 3",
        (url, other_than or ""),
        as_dict=True,
    )
    return any(
        kept.hash_owner(file.content_hash) == file.name and _held_by(file.name, moving=True)
        for file in files
    )


def _on_disk(url: str | None) -> str:
    """The URL of the file on disk that `url` names, as Frappe resolves it."""
    url = unquote(url or "")
    site = frappe.utils.get_url()
    if url.startswith(site):
        url = url[len(site) :]
    for prefix in ("/private/files/", "/files/"):
        if url.startswith(prefix):
            return prefix + posixpath.normpath("/" + url[len(prefix) :].lstrip("/")).lstrip("/")
    return url


def own_file(file: Document, method: str | None = None) -> None:
    """Frappe's `after_insert` of a File: one that Frappe pointed at the file on disk of an
    intake's file or a kept e-invoice gets a file of its own, so that deleting it or making it
    public leaves theirs as it is (REQ-001-PRS-F006, REQ-003-PRS-NF002). Frappe does so with a
    File made from one's URL where another File has the same bytes, as with the copy of a kept
    e-invoice e-mailed a second time, where the first e-mail's copy has them. Frappe's comment
    on the attachment, written before, keeps the URL it was given."""
    if file.file_url and holds_file_on_disk(file.file_url, file.name):
        file.file_url = give_own_file(file.name)


def give_own_file(name: str) -> str:
    """Points the File `name` at a file on disk of its bytes that no file the app holds has:
    another File's of the same bytes, as Frappe shares one among them, or else a new one; with
    Frappe's hash of its bytes, so that Frappe deletes that file only with the last File of
    them. Its new URL."""
    file = frappe.get_doc("File", name)
    # As its URL says, which an older File's flag may not, and Frappe reads it only so.
    file.is_private = int(file.file_url.startswith("/private/"))
    content = file.get_content(encodings=())
    content_hash = get_content_hash(content)
    others = frappe.get_all(
        "File",
        filters={
            "content_hash": content_hash,
            "is_private": file.is_private,
            "file_url": ["!=", file.file_url],
        },
        pluck="name",
        page_length=10,
    )
    for other in (frappe.get_doc("File", other) for other in others):
        if (
            other.exists_on_disk()
            and not holds_file_on_disk(other.file_url)
            and other.get_content(encodings=()) == content
        ):
            url = other.file_url
            break
    else:
        file.flags.new_file = True  # removed again where the transaction is rolled back
        # Written under a name of its own, as Frappe names a file whose name is taken.
        file.save_file(content=content, ignore_existing_file_check=True)
        url = file.file_url
    values = {"file_url": url, "content_hash": content_hash, "is_private": file.is_private}
    frappe.db.set_value("File", name, values, update_modified=False)
    return url


def refuse_file_deletion(file: Document, method: str | None = None) -> None:
    """Frappe's `on_trash` of a File: a file the rows of an intake name, and the kept e-invoice
    of a draft invoice, are deleted only with their record, or by the app as it replaces what
    was read. Once the invoice is submitted, "Protect Attached Files" decides."""
    if file.name in (frappe.flags.haflinger_deletes_files or ()):
        return
    if reason := _held_by(file.name):
        frappe.throw(reason)


def refuse_file_moving(file: Document, method: str | None = None) -> None:
    """Frappe's `before_validate` of a File: such a file, and the kept e-invoice of a submitted
    or cancelled invoice, stays attached to its record, private, with its bytes and its hash, as
    the app looks for it there, and no other File takes its hash (REQ-003-PRS-NF002,
    REQ-001-PRS-F006); refused before Frappe's own `validate` moves a file made public on disk.
    The app moves a file to an intake split off in the database alone."""
    before = None if file.is_new() else file.get_doc_before_save()
    # Frappe moves every File of one hash with the one made public: none takes a held one's. A
    # held one's hash is never Frappe's MD5 of its bytes, so the Files of such a hash, of which
    # a site may have thousands, as of a logo in every e-mail's signature, aren't looked up;
    # those of any other are, as the database finds them, whatever the letter case.
    changed = before is None or before.content_hash != file.content_hash
    if file.content_hash and changed and not _FRAPPES_HASH.fullmatch(file.content_hash):
        holders = frappe.get_all(
            "File",
            filters={"content_hash": file.content_hash, "name": ["!=", file.name or ""]},
            pluck="name",
        )
        for name in holders:
            if reason := _held_by(name, moving=True):
                frappe.throw(reason)
    if before is None:
        return
    url = _on_disk(file.file_url)
    if url != _on_disk(before.file_url) and holds_file_on_disk(url, file.name):
        # Not left in the File, whose rollback would delete the file at its URL.
        file.file_url = before.file_url
        frappe.throw(_("The file on disk of an intake's file or a kept e-invoice is theirs alone."))
    fields = ("attached_to_doctype", "attached_to_name", "file_url", "is_private", "content_hash")
    moved = any(file.get(field) != before.get(field) for field in fields)
    if moved and (reason := _held_by(file.name, moving=True)):
        frappe.throw(reason)


def _own_file(doc: Document, name: str | None) -> Document:
    """The File `name`, where it is one of the intake's own private files; a row naming another,
    as one changed through Frappe's API, is refused (REQ-003-PRS-F009)."""
    stored = frappe.get_doc("File", name) if name and frappe.db.exists("File", name) else None
    if (
        stored is None
        or stored.attached_to_doctype != DOCTYPE
        or stored.attached_to_name != doc.name
        or not stored.is_private
        or not (stored.file_url or "").startswith("/private/files/")
    ):
        frappe.throw(_("The file isn't one of the intake's."))
    return stored


def _keep(
    doc: Document, held: reading.Held, number: int, kept: list[Document]
) -> dict[str, object]:
    """A file the e-invoice holds, kept as a private file of the intake under a cleaned name,
    which ends in `.pdf` for a PDF, so that Frappe checks it for JavaScript; or listed as not
    kept, with Frappe's reason, where Frappe refuses to store it, as such a PDF
    (REQ-003-PRS-F009). Each File kept is added to `kept`."""
    name = held_name(held.file_name, number)
    is_pdf = held.mime_code == "application/pdf" or b"%PDF-" in held.content[:1024]
    if is_pdf and not name.lower().endswith(_PDF):
        name += _PDF
    name = safe_name(name)
    row: dict[str, object] = {"file_name": name, "media_type": _shown(held.mime_code)}
    if not held.content:
        row["result"] = _("not kept: {0}").format(_("the file is empty"))
        return row
    frappe.db.savepoint("haflinger_intake_held")
    written = len(kept)
    try:
        file = _own_file_of(doc, name, held.content, written=kept)
    except Exception as error:
        # The job's time up, or the database's error, ends the reading (ADR-004); anything else,
        # as Frappe's refusal or a PDF it can't check, leaves the file not kept
        # (REQ-003-PRS-F009).
        if isinstance(error, BaseTimeoutException) or of_the_database(error):
            raise
        _remove(kept[written:])
        del kept[written:]
        frappe.db.rollback(save_point="haflinger_intake_held")
        row["result"] = _("not kept: {0}").format(_text(error))
    else:
        row["file"], row["result"] = file.name, _("kept")
    return row


def held_name(name: str | None, number: int) -> str:
    """A held file's name as the intake keeps it (REQ-003-PRS-F009): without the folders it
    names, with ASCII letters, digits, `.`, `-` and `_` only, and not starting with `.`; where
    nothing is left, `attachment-` and its number."""
    base = re.split(r"[/\\]", name or "")[-1]
    cleaned = _UNSAFE.sub("_", base).lstrip(".")
    if len(cleaned) > _NAME:
        stem, extension = os.path.splitext(cleaned)
        extension = extension[:_EXTENSION]
        cleaned = stem[: _NAME - len(extension)] + extension
    return cleaned or f"attachment-{number}"


@frappe.whitelist(methods=["GET"])
def download(intake: str, file: str) -> None:
    """One of the intake's received or held files, handed out as a download, never to be shown
    in the browser (REQ-003-PRS-F009)."""
    doc = frappe.get_doc(DOCTYPE, intake)
    doc.check_permission("read")
    row = next((row for row in (*doc.files, *doc.held_files) if row.file == file), None)
    if row is None:
        frappe.throw(_("The file isn't one of the intake's."))
    stored = _own_file(doc, file)
    # A held file under the name the intake shows; a received one under the name it is stored
    # under, as the one the intake shows has its markup escaped.
    name = row.file_name if row.doctype == "E-Invoice Intake Held File" else stored.file_name
    # Without control characters, which an earlier version kept, and which break the header.
    name = _CONTROL.sub("_", name)
    response = frappe.local.response
    # Frappe decodes the name as Python's escapes, and its header can't carry other than ASCII:
    # an ASCII name, and the whole one beside it as RFC 6266 says.
    response.filename = name.encode("ascii", "replace").decode("ascii").replace("?", "_")
    if response.filename != name:
        response.display_content_as = f"attachment; filename*=UTF-8''{quote(name, safe='')}"
    response.filecontent = stored.get_content(encodings=())
    response.content_type = "application/octet-stream"
    response.type = "download"


def files_html(doc: Document) -> str:
    """The received files, with what became of each, and the files the e-invoice holds, with
    whether each was kept, as HTML, each with its link for download (REQ-003-PRS-F009). The names
    and results are stored with their markup escaped."""
    return _files_table(doc, _("Received files"), doc.files) + _files_table(
        doc, _("Files the e-invoice holds"), doc.held_files
    )


def _files_table(doc: Document, title: str, rows: list[Document]) -> str:
    if not rows:
        return ""
    cells = []
    for row in rows:
        link = ""
        if row.file:
            href = escape_html(f"{_DOWNLOAD}?{urlencode({'intake': doc.name, 'file': row.file})}")
            link = f'<a href="{href}" download>{escape_html(_("Download"))}</a>'
        cells.append(
            f"<tr><td>{row.file_name or ''}</td><td>{row.result or ''}</td><td>{link}</td></tr>"
        )
    head = f"<p><b>{escape_html(title)}</b></p>"
    return f'{head}<table class="table table-bordered"><tbody>{"".join(cells)}</tbody></table>'


def _is_e_invoice(row: Document) -> bool:
    """Whether a received file was read as the intake's e-invoice: marked so, as its result is in
    the language of whoever read it, or, read before files were marked, with the result
    "E-invoice"."""
    return bool(row.e_invoice) or row.result == E_INVOICE


def _keep_e_invoices(
    doc: Document, invoice: Document, kept_files: list[Document] | None = None
) -> None:
    """The intake's e-invoice kept with the purchase invoice (REQ-001-PRS-F005), each File added
    to `kept_files` as soon as it is written, for a rollback to remove."""
    for row in doc.files:
        if _is_e_invoice(row) and row.file:
            stored = _own_file(doc, row.file)
            content = stored.get_content(encodings=())
            kept.keep(invoice, content, safe_name(stored.file_name), written=kept_files)


def refuse_file_rename(file: Document, method: str | None = None, *args: object) -> None:
    """Frappe's `before_rename` of a File: a file the rows of an intake or a kept e-invoice name
    keeps its name, which they name (REQ-003-PRS-NF002, REQ-001-PRS-F006)."""
    if _held_by(file.name, moving=True):
        frappe.throw(_("The file of an intake or of a kept e-invoice keeps its name."))
