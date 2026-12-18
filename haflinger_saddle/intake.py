"""The intake of received e-invoices (REQ-003).

An uploaded file becomes an intake (REQ-003-PRS-F003), whose files a background job reads
(REQ-003-PRS-F005): each XML file or PDF of up to 20 MB (REQ-003-PRS-F007) through Haflinger,
in a child process, within 2 minutes, its official rules and, for a seller in Germany
(REQ-001-PRS-F009), the German VAT check within 45 seconds each (REQ-003-PRS-F008, ADR-004),
the job within 6 minutes. The intake then shows its status and reason, what became of each
file, what was read and the findings in three lists (REQ-003-PRS-F001, REQ-003-PRS-F006).

The operator can close an intake, and read it again, unless it has a draft or is being read
(REQ-003-PRS-F002). The job marks an intake as being read, committed, before it reads, until
the drafts it makes at once are made; a mark left behind, as by a worker the system ended, is
found by Frappe's scheduler, and the intake gets Failed, "reading stopped". The scheduler also
queues again a reading that never started, unless its job still waits or runs.

What a received file says is shown as text: each value from it has its markup escaped, and is
cut, before it is stored in a field the desk shows; what was read is shown as escaped HTML. The
files an e-invoice holds (BT-125) are kept as private files of the intake, with cleaned names;
the intake's links hand out its files only as downloads (REQ-003-PRS-F009).

An e-mail an e-mail account receives for the intake ("Append To") gives an intake holding its
attachments, read as an upload is; reading gives each further e-invoice it holds an intake of
its own, a PDF and an XML file of one e-invoice together, and leaves the other attachments on
the first (REQ-003-PRS-F004). An e-mail Frappe adds to an intake that has one already, as a
reply or by its subject, or files under another document, gets intakes of its own. Only an
intake no one has touched yet takes an e-mail; one whose take failed is read again by taking
the e-mail again.

Reading recognizes the company and the supplier, or says why not; while the intake waits, the
operator can choose either, or create the supplier from the e-invoice, and, also once the
draft is made for it, record the e-invoice's tax ID for a supplier without one
(REQ-003-PRS-F010 to REQ-003-PRS-F012). The reason
an e-invoice read waits for is what is still missing.

Where nothing is missing, reading makes the purchase invoice draft at once; else the operator
makes it, once the reason is resolved, also for a known invoice number or another type code. The
draft holds the mapping's values (`haflinger_saddle.mapping.purchase_invoice`, ADR-005), with
the units, account and kept e-invoice files only ERPNext and the intake know; where ERPNext
refuses it, the intake waits with ERPNext's message and no draft remains (REQ-003-PRS-F015,
REQ-003-PRS-F016). A draft deleted returns its intake to Waiting, and an intake isn't deleted
while its purchase invoice exists (REQ-003-PRS-F002, REQ-003-PRS-NF001).
"""

import hashlib
import json
import os
import posixpath
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import quote, unquote, urlencode

import frappe
from erpnext.controllers.accounts_controller import _get_taxes_and_charges
from erpnext.stock.get_item_details import get_item_tax_map
from frappe import _
from frappe.core.doctype.file.utils import get_content_hash
from frappe.gettext.translate import get_locales
from frappe.locale import get_number_format
from frappe.model import no_value_fields, table_fields
from frappe.model.document import Document
from frappe.model.meta import get_field_precision
from frappe.utils import (
    escape_html,
    flt,
    fmt_money,
    formatdate,
    getdate,
    now_datetime,
    strip_html_tags,
)
from frappe.utils.background_jobs import is_job_enqueued
from redis.exceptions import RedisError
from rq.timeouts import BaseTimeoutException

from haflinger_saddle import (
    codes,
    intake_permissions,
    kept,
    read_labels,
    reading,
    recognition,
    texts,
)
from haflinger_saddle.database import ends_the_transaction, of_the_database
from haflinger_saddle.mapping import purchase_invoice
from haflinger_saddle.mapping.addresses import read_address_fields
from haflinger_saddle.mapping.decimals import DEFAULT_ROUNDING, from_stored
from haflinger_saddle.mapping.errors import MappingError
from haflinger_saddle.mapping.identifiers import compact, same
from haflinger_saddle.texts import N_

DOCTYPE = "E-Invoice Intake"
# The time for the job that reads an intake's files, in seconds (REQ-003-PRS-F005).
JOB_TIME_LIMIT = 360
# The app's texts that an intake stores and the app reads back: written in the language of
# whoever writes them, and compared in each of the app's languages (`_written`,
# REQ-001-PRS-NF004).
# The reason an e-invoice read waits for where nothing is missing, until its draft is made.
NO_DRAFT_YET = N_("no draft made yet")
# The result of a file read as an e-invoice.
E_INVOICE = N_("E-invoice")
READING_STOPPED = N_("reading stopped")
# The reason of an intake whose reading the scheduler queued again, as none started, and of
# one whose reading then didn't start either (REQ-003-PRS-F002).
QUEUED_AGAIN = N_("queued again")
NOT_STARTED = N_("reading not started")
# The reasons an intake waits for whose draft the reading's time ended before, whose draft step
# ended in an error, and whose draft was deleted.
TIME_UP = N_("the reading's time was up before the draft was made")
DRAFT_STOPPED = N_("the draft couldn't be made; an administrator finds why in the Error Log")
DRAFT_DELETED = N_("draft deleted")
# Why a step waits for the intake's reading (REQ-003-PRS-F002).
_BEING_READ = N_("The intake is being read; wait until the reading ends.")
# RQ's timeout for the reading's job: its own time, and a minute beyond, as the job ends itself
# within its time.
_JOB_TIMEOUT = JOB_TIME_LIMIT + 60
# The minute and a half after which RQ's worker ends a job past its timeout at the latest.
_WORKER_GRACE = 90
# The time for the job that takes an e-mail's attachments onto its intake, in seconds.
_TAKE_TIME_LIMIT = 300
# The attachments of one e-mail taken (REQ-003-PRS-F004).
_ATTACHMENTS = 50
# How long after its mark a reading counts as stopped (REQ-003-PRS-F002): beyond the job's RQ
# timeout, its worker's grace and as long again to spare. With Frappe's scheduler looking every
# 4 minutes, an intake whose reading stopped is found within 15 minutes of the start.
STOPPED_AFTER = _JOB_TIMEOUT + 2 * _WORKER_GRACE
# How long an intake stays Received without its reading starting before it is queued again, and
# as long again before it fails (REQ-003-PRS-F002).
_NOT_STARTED_AFTER = 10 * 60
# The longest seller name, invoice number and file name the intake's own fields show, and the
# longest other text from a received file or about it, as a reason or a finding's text; what was
# read keeps them whole. Escaped, such a text stays within its column's 64 KB.
_SHOWN = 140
_TEXT = 8000
# What makes a text markup, escaped; `&` is left as it is, so that a search for a name such as
# "Example GmbH & Co. KG" finds it, and an entity it starts is shown as text all the same.
_MARKUP = str.maketrans({"<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})
# What a held file's name may keep (REQ-003-PRS-F009); anything else becomes `_`. Its longest
# name, and the longest extension it keeps of a longer one.
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]")
_NAME = 100
_EXTENSION = 10
_DOWNLOAD = "/api/method/haflinger_saddle.intake.download"
# The reason a PDF and an XML file of one e-invoice wait for where the PDF holds another XML.
DIFFER = N_("PDF and XML differ")
# A file read as an e-invoice: its row, what was read, whether it is an XML file or a PDF, and the
# SHA-256 of its content.
type _Found = tuple[Document, reading.Read, reading.Kind, str]
# The statuses of an intake whose e-invoice file, or invoice number, a later one may repeat
# (REQ-003-PRS-F013, REQ-003-PRS-F014).
_ACTIVE = ("Draft made", "Waiting")
# What an intake that came by e-mail keeps of it, on each intake it gives.
_EMAIL = ("communication", "email_sender", "email_subject", "email_date")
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
# An address's title, which its name holds with its type, and a number where the name is taken.
_ADDRESS_TITLE = 120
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
_FINDINGS = 500
# Flags, the most severe first; the row counting the findings not listed takes the first.
_SEVERITY = ("fatal", "error", "no verdict", "warning", "information")


@frappe.whitelist(methods=["POST"])
def upload() -> str:
    """The intake of the file uploaded through Frappe's `upload_file` with this method, which
    keeps it as a private file and queues its reading (REQ-003-PRS-F003)."""
    frappe.has_permission(DOCTYPE, "create", throw=True)
    if intake_permissions.companies(frappe.session.user, "create") == []:
        frappe.throw(
            _("Only users who may create purchase invoices can upload e-invoices."),
            frappe.PermissionError,
        )
    content = getattr(frappe.local, "uploaded_file", None)
    file_name = getattr(frappe.local, "uploaded_filename", None)
    if content is None or not file_name:
        frappe.throw(_("No file was uploaded."))
    return create([(file_name, content)]).name


def create(files: Iterable[tuple[str, bytes]]) -> Document:
    """A new intake of the files, each kept as a private file, Received, with its reading queued
    for once the transaction is committed (REQ-003-PRS-F005)."""
    doc = _insert(frappe.get_doc({"doctype": DOCTYPE, "status": "Received"}))
    for file_name, content in files:
        _add_file(doc, file_name, content)
    _save(doc)
    _queue(doc.name)
    return doc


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


def received_email(email: Document, method: str | None = None) -> None:
    """Frappe's `after_insert` of a Communication: an e-mail received for an intake, or by an
    e-mail account that appends to the intake, has its attachments taken, once Frappe has stored
    them and committed (REQ-003-PRS-F004)."""
    if email.sent_or_received == "Received" and (
        email.reference_doctype == DOCTYPE or _appends_to_intake(email.email_account)
    ):
        _queue_take(email.name)


def _appends_to_intake(account: str | None) -> bool:
    if not account:
        return False
    doc = frappe.get_cached_doc("Email Account", account)
    folders = doc.get("imap_folder") or ()
    return doc.append_to == DOCTYPE or any(folder.append_to == DOCTYPE for folder in folders)


def _queue_take(communication: str, intake: str | None = None) -> None:
    """The taking of the e-mail's attachments queued, once: not where it waits or runs already."""
    frappe.enqueue(
        receive,
        queue="long",
        timeout=_TAKE_TIME_LIMIT,
        enqueue_after_commit=True,
        job_id=_take_job(communication),
        deduplicate=True,
        communication=communication,
        intake=intake,
    )


def _take_job(communication: str) -> str:
    return f"haflinger_saddle.intake.receive::{communication}"


def receive(communication: str, intake: str | None = None) -> None:
    """The background job for a received e-mail: its non-empty attachments, kept as received
    files with its sender, subject and date, on `intake`, else on the intake Frappe made for it,
    where no one has touched it yet, else on one of its own, whose reading is then queued. An
    e-mail Frappe added to an earlier intake is shown on its own; the earlier intake stays as it
    was (REQ-003-PRS-F004). An error the job doesn't expect gives the e-mail's intake Failed,
    "reading stopped", logged, rather than one left Received or none; a deadlock, and a wait for
    a lock, is left to Frappe, which runs the job again."""
    email = frappe.get_doc("Communication", communication)
    frappe.db.savepoint("haflinger_intake_receive")
    written: list[Document] = []
    try:
        name = _take(email, intake, written)
    except Exception as error:
        # No e-mail is left without an intake (REQ-003-URS-F002), but for a deadlock, or a wait
        # for a lock, which Frappe retries the job for. The files written leave the disk, which a
        # rollback to a savepoint leaves them on.
        _remove(written)
        _roll_back("haflinger_intake_receive")
        if ends_the_transaction(error):
            raise
        frappe.log_error(title=_("Receiving the e-mail {0} stopped").format(communication))
        doc = _intake_for(email, intake)
        doc.status, doc.reason = "Failed", _(READING_STOPPED)
        _save(doc, ignore_permissions=True)
        return
    if name:
        _queue(name)


def _take(email: Document, intake: str | None, written: list[Document]) -> str | None:
    """The intake that takes the e-mail, with its first `_ATTACHMENTS` attachments that hold
    anything, the others named in its timeline, as the app's note; None where one took it
    already, however often its taking was queued (REQ-003-PRS-F004). Each File written is added
    to `written`."""
    # Locked, so that a second taking waits for the first; then looked for with a lock, as that
    # reads what the first committed, where a plain read sees what was there before the wait.
    frappe.db.get_value("Communication", email.name, "name", for_update=True)
    if frappe.db.get_value(DOCTYPE, {"communication": email.name}, "name", for_update=True):
        return None
    doc = _intake_for(email, intake)
    attachments = frappe.get_all(
        "File",
        filters={"attached_to_doctype": "Communication", "attached_to_name": email.name},
        fields=["name", "file_name"],
        order_by="creation, name",
    )
    further = []
    for file in attachments:
        if len(doc.files) == _ATTACHMENTS:
            further.append(file)
        elif content := frappe.get_doc("File", file.name).get_content(encodings=()):
            _add_file(doc, file.file_name, content, written=written)
    _save(doc, ignore_permissions=True)
    if further:
        names = ", ".join(_text(file.file_name) for file in further)
        doc.add_comment(
            "Info",
            _("Not taken, as the first {0} attachments of an e-mail are: {1}").format(
                _ATTACHMENTS, names
            ),
        )
    return doc.name


def _intake_for(email: Document, intake: str | None) -> Document:
    """The intake for the e-mail, with its sender, subject and date: `intake`, else the one
    Frappe made for it, where no one has touched it yet; else a new one, to which the e-mail is
    moved where Frappe added it to another intake."""
    if intake is None and email.reference_doctype == DOCTYPE:
        intake = email.reference_name
    doc = _untouched(intake)
    if doc is None:
        doc = frappe.get_doc({"doctype": DOCTYPE, "status": "Received"})
        doc.email_sender = email.sender
        _insert(doc, ignore_permissions=True)
        if email.reference_doctype == DOCTYPE:
            email.db_set("reference_name", doc.name, update_modified=False)
    doc.communication, doc.email_sender = email.name, email.sender
    # Taken, its reading has its time again, also one the scheduler queued again.
    doc.reason = None
    doc.email_subject = _text(email.subject or "")
    doc.email_date = email.communication_date
    return doc


def _untouched(intake: str | None) -> Document | None:
    """The intake, locked, where it is Received, not being read, and without an e-mail or files;
    else None."""
    if not intake:
        return None
    found = frappe.db.get_value(
        DOCTYPE,
        intake,
        ["status", "reading_started", "communication"],
        as_dict=True,
        for_update=True,
    )
    if not found or found.status != "Received" or found.reading_started or found.communication:
        return None
    if frappe.db.exists("E-Invoice Intake File", {"parenttype": DOCTYPE, "parent": intake}):
        return None
    return frappe.get_doc(DOCTYPE, intake)


@frappe.whitelist(methods=["POST"])
def close(intake: str, reason: str | None = None) -> None:
    """The intake Closed by the operator, with the reason, also in its timeline, as when the
    invoice is rejected, unless `_close_refusal` says why not (REQ-003-PRS-F002); one holding an
    e-invoice it read is marked so, for good (REQ-003-PRS-NF001)."""
    doc = _changeable(intake, _close_refusal)
    if not (reason or "").strip():
        frappe.throw(
            _("Give the reason for closing the intake, such as why the invoice is rejected.")
        )
    # Cut before it is escaped, by `_text`, so that no escape is split.
    closed = _("closed by {0}: {1}").format(frappe.session.user, _text((reason or "").strip()))
    doc.status, doc.reason = "Closed", closed
    if doc.read_values:
        doc.closed_with_e_invoice = 1
    _save(doc)
    doc.add_comment("Comment", closed)


@frappe.whitelist(methods=["POST"])
def close_several(intakes: list[str] | str, reason: str | None = None) -> list[list[str]]:
    """The intakes closed by the operator from the list, with one reason; each that can't be
    closed, with why, also where the queue doesn't answer whether its e-mail is being taken, and
    the others closed (REQ-003-PRS-F002)."""
    names = frappe.parse_json(intakes) if isinstance(intakes, str) else intakes
    if not (reason or "").strip():
        frappe.throw(
            _("Give the reason for closing the intakes, such as why the invoices are rejected.")
        )
    refused: list[list[str]] = []
    for name in names:
        frappe.db.savepoint("haflinger_close")
        try:
            close(str(name), reason)
        except (frappe.ValidationError, frappe.PermissionError, RedisError) as error:
            frappe.db.rollback(save_point="haflinger_close")
            refused.append([str(name), _refusal_text(error)])
    return refused


def _refusal_text(error: Exception) -> str:
    """Frappe's or ERPNext's refusal as text, on one line and without tags. For a permission,
    the message Frappe logged, which says why, as the field linking a record the user may not
    use, else the one in its flags, which only names the right; the error itself often holds
    none. Frappe's messages and flag are cleared, done with."""
    said = str(error)
    if isinstance(error, frappe.PermissionError):
        logged = [
            entry.get("message")
            for entry in frappe.get_message_log()
            if isinstance(entry, dict) and entry.get("message")
        ]
        flagged = frappe.flags.pop("error_message", None)
        said = (logged[-1] if logged else None) or flagged or said
    frappe.clear_messages()
    return " ".join(strip_html_tags(str(said)).split()) or type(error).__name__


def next_step(doc: Document, *, may_change: bool, may_create_supplier: bool) -> str | None:
    """What the operator does next with the intake, for its status and reason, without a step
    the user may not take (REQ-003-PRS-F001); none for a closed one, nor once its purchase
    invoice is submitted."""
    if doc.status == "Received":
        return _(
            "The intake waits for its reading, which takes a few minutes. Where every new intake "
            "stays Received, no worker for the long queue runs: tell the administrator."
        )
    # As while its draft is made at once: no step is taken meanwhile (REQ-003-PRS-F002).
    if being_read(doc.reading_started):
        return _(_BEING_READ)
    if doc.status == "Draft made":
        return _invoice_step(doc.purchase_invoice, may_change=may_change)
    if not may_change:
        return None
    if doc.status == "Failed" and (
        _written(doc.reason, READING_STOPPED) or _written(doc.reason, NOT_STARTED)
    ):
        return _(
            "The reading stopped or didn't start, as when the worker for the long queue doesn't "
            "run or lacks memory: tell the administrator, then click Read again."
        )
    if doc.status == "Failed":
        return _(
            "Where the cause is gone, click Read again; to reject the file, close the intake with "
            "the reason."
        )
    if doc.status == "Not an e-invoice":
        return _(
            "The files hold no e-invoice. Where they hold an invoice, enter the purchase invoice "
            "by hand from them, attach them to it, then close the intake; where they hold none, "
            "as an e-mail that is no invoice, close the intake."
        )
    if doc.status == "Duplicate":
        if frappe.db.get_value(DOCTYPE, doc.earlier, "status") in _ACTIVE:
            return _("The same e-invoice file came before as {0}: close this intake.").format(
                doc.earlier
            )
        return _(
            "{0}, which had the same e-invoice file, is closed or gone: click Read again to read "
            "this intake on its own, or close it."
        ).format(doc.earlier)
    if doc.status != "Waiting":
        return None
    if not doc.company and frappe.has_permission("Company", "write"):
        return _(
            "Choose the company, save, then click Create draft. So that the next e-invoice is "
            "recognized, enter the company's VAT ID as its Tax ID."
        )
    if not doc.company:
        return _(
            "Choose the company, save, then click Create draft. So that the next e-invoice is "
            "recognized, ask someone who may change companies, as an Accounts Manager, to enter "
            "the company's VAT ID as its Tax ID."
        )
    if not doc.supplier and may_create_supplier and _create_supplier_refusal(doc) is None:
        return _(
            "Choose the supplier, or click Create supplier where it is a new one; save, then "
            "click Create draft."
        )
    if not doc.supplier and may_create_supplier:
        return _(
            "Choose the supplier, save, then click Create draft; where it is a new one, create "
            "it under Supplier, as the e-invoice names no seller (BT-27)."
        )
    if not doc.supplier:
        return _(
            "Choose the supplier, save, then click Create draft; where it is a new one, ask "
            "someone who may create suppliers, as a Purchase Master Manager."
        )
    # The type code named at the operator's Create draft, which the differing files or the known
    # number went to already (REQ-003-PRS-F028).
    if _type_code_named(doc.draft_reason):
        return _draft_step(doc)
    if doc.differ:
        return _(
            "Compare the PDF and the XML file: where the XML file is the invoice, click Create "
            "draft, which takes it; else close the intake."
        )
    if doc.earlier:
        return _(
            "Check {0}: where this is another invoice with the same number, click Create draft; "
            "where it is the same invoice, close this intake."
        ).format(doc.earlier)
    return _draft_step(doc)


def _draft_step(doc: Document) -> str:
    """What the operator does about the reason the draft waits for, or makes the draft."""
    reason = doc.draft_reason
    if not reason:
        return _("Click Create draft.")
    # The reason is in the language it was written in, which may be another than the reader's.
    languages = _languages()
    if any(reason.startswith(_text(_unit_template(lang).split("{0}")[0])) for lang in languages):
        no_unit = any(_text(_no_unit(lang)) in reason for lang in languages)
        if any(not row.uom for row in doc.units) and no_unit:
            if frappe.has_permission("Common Code", "write"):
                return _(
                    "Pick the unit of measure for each code under Units, save, then click Create "
                    "draft. So that the next e-invoice takes a code no unit carries, link its unit "
                    "to it in the code list of units: open the code's Common Code and add the UOM "
                    "under Applies To."
                )
            return _(
                "Pick the unit of measure for each code under Units, save, then click Create "
                "draft. So that the next e-invoice takes a code no unit carries, ask a System "
                "Manager to link its unit to it in the code list of units."
            )
        if any(not row.uom for row in doc.units):
            return _(
                "Pick the unit of measure for each code under Units, save, then click Create draft."
            )
        return _("The units are picked: click Create draft.")
    if _written(reason, TIME_UP):
        return _("Click Create draft.")
    if _written(reason, DRAFT_DELETED):
        return _(
            "Click Create draft for a new draft; to reject the invoice, close the intake with the "
            "reason."
        )
    if _written(reason, DRAFT_STOPPED):
        return _(
            "Click Create draft to try again; where it fails again, tell the administrator, who "
            "finds why in the Error Log."
        )
    if _type_code_named(reason):
        return _(
            "Check the type code and, where the e-invoice names an invoice it corrects, whether "
            "that one is booked already; then click Create draft, which makes an invoice of it, or "
            "close the intake with the reason."
        )
    return _(
        "Resolve what the reason names, then click Create draft. Where the draft can't take the "
        "e-invoice, as a credit note with a negative net total, enter the purchase invoice by "
        "hand from it, then close the intake."
    )


def _type_code_named(reason: str | None) -> bool:
    """Whether the draft's reason is its e-invoice's type code, which the operator's Create draft
    makes an invoice of (REQ-003-PRS-F028), in whichever of the app's languages it was written."""
    if not reason:
        return False
    for lang in _languages():
        start = _("the draft can't take: {0}", lang=lang).split("{0}")[0]
        for refusal in purchase_invoice.TYPE_CODE_REFUSALS:
            prefix = start + _(refusal, lang=lang).split("{0}")[0]
            if reason.startswith((prefix, _text(prefix))):
                return True
    return False


def _languages() -> list[str]:
    """The languages the app writes its texts in: English, and each it has a translation for."""
    return ["en", *get_locales("haflinger_saddle")]


def _written(stored: str | None, text: str) -> bool:
    """Whether a stored reason is the app's text, in English or in whichever of its languages it
    was written (REQ-001-PRS-NF004), stored as it is or escaped, as `_text` stores it. A reason
    is compared only where it was written moments before, or minutes, as the scheduler's: a
    translation changed since leaves an older one unrecognized."""
    if stored is None:
        return False
    said = {text, *(_(text, lang=lang) for lang in _languages())}
    return stored in said or stored in {_text(each) for each in said}


def last_invoice(name: str) -> tuple[str, int | None]:
    """The purchase invoice, or the last amendment of it, and its docstatus; `None` where it is
    gone."""
    invoice = name
    while (docstatus := frappe.db.get_value(PURCHASE_INVOICE, invoice, "docstatus")) == 2:
        amended = frappe.db.get_value(PURCHASE_INVOICE, {"amended_from": invoice}, "name")
        if not amended:
            break
        invoice = amended
    return invoice, docstatus


def _invoice_step(name: str, *, may_change: bool) -> str | None:
    """What the operator does with the intake's purchase invoice, or the last amendment of it:
    review and submit a draft, which a user who may delete it deletes to reject the invoice;
    amend a cancelled one, or close the intake, which keeps it on record; nothing once it is
    submitted."""
    invoice, docstatus = last_invoice(name)
    if docstatus == 0:
        step = _("Review the purchase invoice draft {0} and submit it.").format(invoice)
        may_delete = frappe.has_permission(PURCHASE_INVOICE, "delete", doc=invoice)
        if invoice == name and may_change and may_delete:
            step += " " + _(
                "To reject the invoice, delete the draft, then close the intake with the reason."
            )
        elif invoice == name and may_change:
            step += " " + _(
                "To reject the invoice, ask someone who may delete purchase invoices, as an "
                "Accounts Manager, to delete the draft, then close the intake with the reason."
            )
        return step
    if docstatus == 2:
        step = _("The purchase invoice {0} is cancelled: amend it to book the invoice.")
        step = step.format(invoice)
        if may_change:
            step += " " + _(
                "To reject the invoice, close the intake with the reason; the cancelled invoice "
                "stays on record."
            )
        return step
    return None


@frappe.whitelist(methods=["POST"])
def read_again(intake: str) -> None:
    """The intake Received again, without what was read and found, and its reading queued, unless
    `_read_again_refusal` says why not (REQ-003-PRS-F002). An intake of an e-mail without files,
    as one whose take failed or never ran, takes the e-mail's attachments again
    (REQ-003-PRS-F004)."""
    doc = _changeable(intake, _read_again_refusal)
    email = _email_to_take(doc)
    held = _clear(doc)
    doc.status, doc.reason, doc.reading_started = "Received", None, None
    for row in doc.files:
        row.result, row.e_invoice = None, 0
    if email:
        doc.communication = None
    _save(doc)
    _delete(held)
    if email:
        _queue_take(email, doc.name)
    else:
        _queue(doc.name)


def _email_of(doc: Document) -> str | None:
    """The e-mail of the intake: the one it took, else the last one received for it."""
    return doc.communication or frappe.db.get_value(
        "Communication",
        {"reference_doctype": DOCTYPE, "reference_name": doc.name, "sent_or_received": "Received"},
        "name",
        order_by="creation desc",
    )


def _changeable(intake: str, refusal: Callable[[Document], str | None]) -> Document:
    """The intake, where the user may change it and `refusal` finds nothing against the step."""
    doc = frappe.get_doc(DOCTYPE, intake)
    doc.check_permission("write")
    if why := refusal(doc):
        frappe.throw(why)
    return doc


def offers(doc: Document, *, may_change: bool, may_create_supplier: bool) -> dict[str, bool]:
    """The steps the intake's form offers its user, each where the step's own refusal finds
    nothing against it, so that the form offers no step the server refuses (REQ-003-PRS-F001).
    Whether its e-mail is being taken is asked of the queue once; where the queue doesn't
    answer, the form offers the steps and leaves the check to the step."""
    taken = False
    if may_change:
        try:
            taken = _being_taken(doc)
        except Exception:  # noqa: BLE001 - the form opens without the queue; the step checks
            taken = False
    return {
        "close": may_change and _close_refusal(doc, taken=taken) is None,
        "read_again": may_change and _read_again_refusal(doc, taken=taken) is None,
        "create_draft": may_change and _create_draft_refusal(doc) is None,
        "create_supplier": may_change
        and may_create_supplier
        and _create_supplier_refusal(doc) is None,
    }


def _close_refusal(doc: Document, *, taken: bool | None = None) -> str | None:
    """Why the intake can't be closed: it is closed, has a draft, other than a cancelled purchase
    invoice, is being read, or its e-mail is being taken, which would give the e-mail an intake
    of its own again (REQ-003-PRS-F002)."""
    if doc.status == "Closed":
        return _("The intake is closed already.")
    if doc.status == "Draft made" and last_invoice(doc.purchase_invoice or "")[1] != 2:
        return _("The intake has a draft; it is closed with its purchase invoice.")
    if being_read(doc.reading_started):
        return _(_BEING_READ)
    if _being_taken(doc) if taken is None else taken:
        return _("The e-mail is being taken; wait until it is, then close the intake.")
    return None


def _read_again_refusal(doc: Document, *, taken: bool | None = None) -> str | None:
    """Why the intake isn't read again: it has a draft, is being read, keeps its purchase
    invoice, or its e-mail's attachments are being taken (REQ-003-PRS-F002)."""
    if doc.status == "Draft made":
        return _("The intake has a draft; it is closed with its purchase invoice.")
    if being_read(doc.reading_started):
        return _(_BEING_READ)
    if doc.purchase_invoice:
        invoice = last_invoice(doc.purchase_invoice)[0]
        return _("The intake keeps its purchase invoice {0}; it isn't read again.").format(invoice)
    if _being_taken(doc) if taken is None else taken:
        return _("The e-mail is being taken; wait until it is, then read the intake again.")
    return None


def _create_draft_refusal(doc: Document) -> str | None:
    """Why the operator can't make the intake's draft: it is being read, or doesn't wait with its
    company, supplier and what was read (REQ-003-PRS-F002, REQ-003-PRS-F015)."""
    if being_read(doc.reading_started):
        return _(_BEING_READ)
    if doc.status != "Waiting" or not doc.company or not doc.supplier or not doc.read_values:
        return _("A draft is made only of an intake waiting with its company and supplier.")
    return None


def _create_supplier_refusal(doc: Document) -> str | None:
    """Why the operator can't create the supplier from the intake: it doesn't wait for one, or its
    e-invoice names no seller (BT-27) (REQ-003-PRS-F012); nor while it is being read
    (REQ-003-PRS-F002)."""
    if being_read(doc.reading_started):
        return _(_BEING_READ)
    if doc.status != "Waiting" or doc.supplier or not _seller(doc).get("name"):
        return _("The intake isn't waiting for a supplier the e-invoice names.")
    return None


def _being_taken(doc: Document) -> bool:
    """Whether the taking of the e-mail the intake takes when read again waits or runs
    (REQ-003-PRS-F004)."""
    email = _email_to_take(doc)
    return bool(email and is_job_enqueued(_take_job(email)))


def _email_to_take(doc: Document) -> str | None:
    """The e-mail whose attachments an intake without files takes when it is read again, as one
    whose take failed or never ran; the refusals wait for that taking (REQ-003-PRS-F004)."""
    return None if doc.files else _email_of(doc)


def being_read(started: datetime | None) -> bool:
    """Whether an intake is being read: marked, as it is until the drafts reading makes at once
    are made, and not as long ago as a reading counts as stopped, whether or not the scheduler
    found it (REQ-003-PRS-F002)."""
    return started is not None and not _stopped(started)


def _stopped(started: datetime | None) -> bool:
    return started is not None and started < now_datetime() - timedelta(seconds=STOPPED_AFTER)


def _queue(intake: str) -> None:
    """The intake's reading queued, once: not where it waits or runs already."""
    frappe.enqueue(
        read,
        queue="long",
        timeout=_JOB_TIMEOUT,
        enqueue_after_commit=True,
        job_id=_read_job(intake),
        deduplicate=True,
        intake=intake,
    )


def _read_job(intake: str) -> str:
    return f"haflinger_saddle.intake.read::{intake}"


def find_stopped() -> None:
    """Frappe's scheduler: each intake whose reading was marked more than `STOPPED_AFTER` ago and
    neither ended nor failed gets Failed, "reading stopped"; each that stayed Received
    `_NOT_STARTED_AFTER` without its reading starting, and whose job neither waits nor runs, has
    it queued again, once, and then gets Failed, "reading not started" (REQ-003-PRS-F002). Each
    intake is checked on its own: an error is logged and costs no other's check."""
    now = now_datetime()
    for name in frappe.get_all(
        DOCTYPE,
        filters={
            "status": "Received",
            "reading_started": ["<", now - timedelta(seconds=STOPPED_AFTER)],
        },
        pluck="name",
    ):
        _check(name, _fail_if_stopped)
    for name in frappe.get_all(
        DOCTYPE,
        filters={
            "status": "Received",
            "reading_started": ["is", "not set"],
            "modified": ["<", now - timedelta(seconds=_NOT_STARTED_AFTER)],
        },
        pluck="name",
    ):
        _check(name, _queue_again)


def _check(intake: str, check: Callable[[str], None]) -> None:
    frappe.db.savepoint("haflinger_intake_check")
    try:
        check(intake)
    except Exception:  # noqa: BLE001 - one intake's error stops no other's check
        _roll_back("haflinger_intake_check")
        frappe.log_error(title=_("Checking the e-invoice intake {0} stopped").format(intake))


def _fail_if_stopped(intake: str) -> None:
    # Again, locked: a job may have ended the reading since.
    found = frappe.db.get_value(
        DOCTYPE, intake, ["status", "reading_started"], as_dict=True, for_update=True
    )
    if found and found.status == "Received" and _stopped(found.reading_started):
        _fail_stopped(intake)


def _queue_again(intake: str) -> None:
    found = frappe.db.get_value(
        DOCTYPE, intake, ["status", "reading_started", "reason"], as_dict=True, for_update=True
    )
    if not found or found.status != "Received" or found.reading_started:
        return
    doc = frappe.get_doc(DOCTYPE, intake)
    # An e-mail's intake whose attachments weren't taken; one that took them is read.
    email = None if doc.communication else _email_to_take(doc)
    # A job that waits in a busy queue, or runs, isn't lost.
    if is_job_enqueued(_read_job(intake)) or (email and is_job_enqueued(_take_job(email))):
        return
    if _written(found.reason, QUEUED_AGAIN):
        _fail_stopped(intake, _(NOT_STARTED))
        return
    # Changed, so that it waits as long again before it fails.
    frappe.db.set_value(DOCTYPE, intake, "reason", _(QUEUED_AGAIN))
    if email:
        _queue_take(email, intake)
    else:
        _queue(intake)


def read(intake: str) -> None:
    """The background job: the intake's files read, and what was read and found stored on it,
    replacing what was there. An intake that isn't Received, or is being read already, is left
    as it is; else it is marked as being read, committed, until the job ends. An error the job
    doesn't expect gives Failed, "reading stopped", logged in Frappe's error log, rather than an
    intake left Received."""
    if not _start(intake):
        return
    frappe.db.savepoint("haflinger_intake_read")
    kept: list[Document] = []
    try:
        read_intakes = _read(frappe.get_doc(DOCTYPE, intake), kept)
    except Exception:  # noqa: BLE001 - no intake is left Received (REQ-003-URS-F002)
        # Rolling back to a savepoint leaves the held files written on disk.
        _remove(kept)
        _roll_back("haflinger_intake_read")
        frappe.log_error(title=_("Reading the e-invoice intake {0} stopped").format(intake))
        _fail_stopped(intake)
        return
    # The reading kept before the drafts are made, and each draft on its own, as a database that
    # ends the transaction for a deadlock takes the savepoints with it (REQ-003-PRS-F002).
    frappe.db.commit()  # nosemgrep
    time_up: BaseTimeoutException | None = None
    for each in read_intakes:
        if time_up is None:
            try:
                _draft_at_once(each)
            except BaseTimeoutException as error:
                time_up = error
        elif _drafts_at_once(each):
            _wait_after_error(each.name, _(TIME_UP))
        # The intake is no longer being read.
        frappe.db.set_value(DOCTYPE, each.name, "reading_started", None)
        frappe.db.commit()  # nosemgrep
    if time_up is not None:
        # The job's time is up: what it says is kept, and the job ends (ADR-004).
        raise time_up


def _roll_back(save_point: str) -> None:
    try:
        frappe.db.rollback(save_point=save_point)
    except Exception:  # noqa: BLE001 - the database ended the transaction, the savepoint too
        frappe.db.rollback()


def _remove(files: list[Document]) -> None:
    """The files the job wrote, gone from disk, where their records are rolled back: each is a
    file of its own, which no other record points at (`kept.write_own`)."""
    for file in files:
        file.delete_file_data_content()


def _fail_stopped(intake: str, reason: str | None = None) -> None:
    """The intake Failed, "reading stopped" or the reason given, and so each file it has no
    result for."""
    reason = reason or _(READING_STOPPED)
    frappe.db.set_value(
        DOCTYPE, intake, {"status": "Failed", "reason": reason, "reading_started": None}
    )
    frappe.db.set_value(
        "E-Invoice Intake File",
        {"parenttype": DOCTYPE, "parent": intake, "result": ["is", "not set"]},
        "result",
        _("not read: {0}").format(reason),
    )


def _start(intake: str) -> bool:
    """Whether the intake is Received and not being read; if so, it is marked as being read,
    committed, so that a reading that stops leaves its mark (REQ-003-PRS-F002)."""
    found = frappe.db.get_value(
        DOCTYPE, intake, ["status", "reading_started"], as_dict=True, for_update=True
    )
    if not found or found.status != "Received" or found.reading_started:
        return False
    frappe.db.set_value(DOCTYPE, intake, "reading_started", now_datetime())
    # The mark has to outlast a job the system ends.
    frappe.db.commit()  # nosemgrep
    return True


def _read(doc: Document, kept: list[Document]) -> list[Document]:
    job_deadline = time.monotonic() + JOB_TIME_LIMIT
    found: list[_Found] = []
    split_off: list[Document] = []
    failure: str | None = None
    no_e_invoice: list[str] = []
    for row in doc.files:
        content = _own_file(doc, row.file).get_content(encodings=())
        now = time.monotonic()
        if (kind := reading.kind(content)) is None:
            row.result = _("not read: neither an XML file nor a PDF")
            continue
        if len(content) > reading.MAX_SIZE:
            row.result = _("not read: too large")
            failure = failure or _("too large", context="E-Invoice Intake")
            continue
        if now >= job_deadline:
            row.result = _("not read in time")
            failure = failure or _("time limit", context="E-Invoice Intake")
            continue
        timeout = min(job_deadline - now, reading.FILE_TIME_LIMIT)
        try:
            read_file = reading.read_file(content, timeout=timeout)
        except reading.Refused as error:
            row.result = _("refused: {0}").format(_said(error))
            failure = failure or f"{row.file_name}: {_said(error)}"
        except reading.NotAnEInvoice as error:
            row.result = _("no e-invoice: {0}").format(_said(error))
            no_e_invoice.append(f"{row.file_name}: {_said(error)}")
        except reading.TooLarge as error:
            row.result = _("too large: {0}").format(_said(error))
            failure = failure or _("too large", context="E-Invoice Intake")
        except reading.OutOfTime as error:
            # With Haflinger's reason, where Haflinger stopped for its own time limit.
            reason = _said(error)
            row.result = _("not read: time limit")
            if reason:
                row.result = _("not read: time limit: {0}").format(reason)
            failure = failure or _("time limit", context="E-Invoice Intake")
        except reading.Stopped as error:
            frappe.log_error(
                title=_("Reading {0} of {1} stopped").format(row.file_name, doc.name),
                message=str(error),
            )
            row.result = _("not read: {0}").format(_(READING_STOPPED))
            failure = failure or _(READING_STOPPED)
        else:
            row.result, row.e_invoice = _(E_INVOICE), 1
            found.append((row, read_file, kind, hashlib.sha256(content).hexdigest()))
    held = _clear(doc)
    if found:
        first, *others = _e_invoices(found)
        _settle(doc, first, kept, job_deadline)
        if others:
            # Saved first, so that the e-mail's further intakes are checked against it
            # (REQ-003-PRS-F013, REQ-003-PRS-F014).
            _save(doc, ignore_permissions=True)
        split_off = [_split_off(doc, e_invoice, kept, job_deadline) for e_invoice in others]
    elif failure is not None:
        doc.status, doc.reason = "Failed", _cut(failure, _TEXT)
    else:
        doc.status = "Not an e-invoice"
        doc.reason = _cut("; ".join(no_e_invoice), _TEXT) or _("no XML file and no PDF")
    _save(doc, ignore_permissions=True)
    _delete(held)
    return [doc, *split_off]


def _e_invoices(
    found: list[_Found],
) -> list[list[_Found]]:
    """The files read, as e-invoices in the order of their first file: a PDF and an XML file with
    the same seller name and invoice number (BT-1) are one e-invoice; any other file is one of
    its own, as a second XML file with that number (REQ-003-PRS-F004)."""
    e_invoices: list[list[_Found]] = []
    open_pair: dict[tuple[str, str], list[_Found]] = {}
    for item in found:
        values = item[1].values
        seller, number = (values.get("seller") or {}).get("name"), values.get("number")
        key = (str(seller), str(number)) if seller and number else None
        pair = open_pair.pop(key, None) if key else None
        if pair is not None and pair[0][2] != item[2]:
            pair.append(item)
            continue
        e_invoices.append([item])
        if key:
            open_pair[key] = e_invoices[-1]
    return e_invoices


def _settle(
    doc: Document,
    e_invoice: list[_Found],
    kept: list[Document],
    deadline: float,
) -> None:
    """What was read of one e-invoice stored on its intake, from its XML file where it came
    with a PDF; Waiting, "PDF and XML differ", where the XML the PDF holds isn't that XML file
    byte for byte (REQ-003-PRS-F004); Duplicate, linked, where that file is an earlier intake's
    in Draft made or Waiting (REQ-003-PRS-F013)."""
    chosen = next((item for item in e_invoice if item[2] == "xml"), e_invoice[0])
    read_file, sha256 = chosen[1], chosen[3]
    earlier = frappe.db.get_value(
        DOCTYPE,
        {"e_invoice_sha256": sha256, "status": ["in", _ACTIVE], "name": ["!=", doc.name]},
        "name",
        order_by="creation asc",
    )
    # A duplicate keeps no second copy of the files its e-invoice holds.
    _store(doc, read_file, kept, deadline, keep_held=not earlier)
    doc.e_invoice_sha256 = sha256
    doc.differ = len({item[1].xml_sha256 for item in e_invoice}) > 1
    # A company or supplier the intake has, as one the operator chose, is kept.
    if not doc.company:
        company = recognition.company(read_file.values)
        doc.company, doc.company_reason = company.name, _text(company.reason or "") or None
        doc.warnings = _text(company.warning or "") or None
    if not doc.supplier:
        supplier = recognition.supplier(read_file.values)
        doc.supplier, doc.supplier_reason = supplier.name, _text(supplier.reason or "") or None
    doc.flags.from_reading = True
    if earlier:
        # Its company and supplier still decide who sees it (REQ-003-PRS-NF001).
        doc.status, doc.earlier_doctype, doc.earlier = "Duplicate", DOCTYPE, earlier
        doc.reason = _("the same e-invoice file as {0}").format(earlier)
        return
    doc.status = "Waiting"
    doc.reason = waiting_reason(doc)


def waiting_reason(doc: Document) -> str:
    """What an e-invoice read waits for: what is still missing, or the earlier record with its
    invoice number, else its draft."""
    parts = [_(DIFFER)] if doc.differ else []
    if not doc.company:
        parts.append(doc.company_reason or _("company not recognized"))
    if not doc.supplier:
        parts.append(doc.supplier_reason or _("supplier not recognized"))
    if doc.earlier:
        known = _("a known invoice number: {0} {1}")
        parts.append(known.format(_(doc.earlier_doctype), _text(doc.earlier)))
    if doc.draft_reason:
        parts.append(doc.draft_reason)
    return "; ".join(parts) or _(NO_DRAFT_YET)


def _known_number(doc: Document) -> tuple[str, str] | None:
    """Another intake in Draft made or Waiting, read earlier, else the purchase invoice that
    isn't cancelled, of the intake's supplier with its invoice number (BT-1), compared exactly
    (REQ-003-PRS-F014). An intake that names this one came after it."""
    if not doc.supplier or not doc.invoice_number:
        return None
    intakes = frappe.get_all(
        DOCTYPE,
        filters={"supplier": doc.supplier, "status": ["in", _ACTIVE], "name": ["!=", doc.name]},
        fields=["name", "invoice_number", "earlier"],
        order_by="creation asc",
    )
    for row in intakes:
        if row.invoice_number == doc.invoice_number and row.earlier != doc.name:
            return DOCTYPE, row.name
    number = (json.loads(doc.read_values) if doc.read_values else {}).get("number")
    invoices = frappe.get_all(
        "Purchase Invoice",
        filters={"supplier": doc.supplier, "docstatus": ["!=", 2]},
        fields=["name", "bill_no"],
        order_by="creation asc",
    )
    # As the draft's bill number holds it, or one made before (REQ-003-PRS-NF004).
    numbers = {str(number), purchase_invoice.as_data(str(number))} if number else set()
    for row in invoices:
        if row.bill_no in numbers:
            return "Purchase Invoice", row.name
    return None


def validate(doc: Document) -> None:
    """The intake's own check as it is saved: the company and supplier are the operator's to
    choose only while it waits, and its reason then follows them (REQ-003-PRS-F010,
    REQ-003-PRS-F011), and the earlier record with its invoice number (REQ-003-PRS-F014)."""
    if doc.is_new():
        # Frappe gives a new record the user's default company, which reading would keep as
        # chosen; an intake's company is recognized or chosen.
        doc.company = doc.supplier = None
    before = doc.get_doc_before_save()
    if before is not None and not doc.flags.from_reading and before.status != "Waiting":
        for field in ("company", "supplier"):
            if doc.has_value_changed(field):
                frappe.throw(
                    _("The company and supplier can be chosen only while the intake waits.")
                )
    if doc.status == "Waiting":
        # Also for a supplier the operator chose (REQ-003-PRS-F014).
        doc.earlier_doctype, doc.earlier = _known_number(doc) or (None, None)
        doc.reason = waiting_reason(doc)


def _free_name(doctype: str, name: str) -> str | None:
    """A record name of its own for a new record named after `name`, as ERPNext gives a second
    customer of one name; None where `name` is free, and the record is named as it would be."""
    if not frappe.db.exists(doctype, name):
        return None
    number = 2
    while frappe.db.exists(doctype, f"{name} - {number}"):
        number += 1
    return f"{name} - {number}"


def _seller(doc: Document) -> dict[str, Any]:
    return (json.loads(doc.read_values) if doc.read_values else {}).get("seller") or {}


def offers_for_supplier(doc: Document) -> bool:
    """Whether the intake offers to add what its e-invoice states to its supplier, the tax ID
    or an account: while it waits or has its draft, not while it waits with its draft deleted,
    as to reject the invoice before closing the intake; once it has its draft, only while the
    draft, or the last amendment of it, isn't cancelled and names that supplier, as the operator
    may have moved it to another (REQ-003-PRS-F011, REQ-003-PRS-F019)."""
    if doc.status not in ("Waiting", DRAFT_MADE) or not doc.supplier:
        return False
    if doc.status == "Waiting" and _written(doc.draft_reason, DRAFT_DELETED):
        return False
    if doc.purchase_invoice:
        invoice, docstatus = last_invoice(doc.purchase_invoice)
        supplier = frappe.db.get_value(PURCHASE_INVOICE, invoice, "supplier")
        return docstatus in (0, 1) and supplier == doc.supplier
    return True


def tax_id_offer(doc: Document) -> str | None:
    """The tax ID to record for the intake's supplier where it has none and no other supplier
    holds it: the e-invoice's VAT identifier (BT-31), else its tax number (BT-32), while the
    intake offers it (REQ-003-PRS-F011)."""
    if not offers_for_supplier(doc):
        return None
    if frappe.db.get_value("Supplier", doc.supplier, "tax_id"):
        return None
    value = _tax_id(_seller(doc))
    if value is None or _held_elsewhere(doc.supplier, value):
        return None
    return value


def _held_elsewhere(supplier: str, tax_id: str) -> bool:
    """Whether another supplier that isn't disabled holds the tax ID, as recognition compares
    it: a second would leave both unrecognized by it (REQ-003-PRS-F011)."""
    held = {tax_id, purchase_invoice.as_data(tax_id)}
    others = frappe.get_all(
        "Supplier",
        filters={"disabled": 0, "name": ["!=", supplier], "tax_id": ["is", "set"]},
        pluck="tax_id",
    )
    return any(other in held or same(other, tax_id) for other in others)


def _tax_id(seller: dict[str, Any]) -> str | None:
    """The seller's VAT identifier (BT-31), without white space and in capital letters
    (REQ-001-PRS-F010), else its tax number (BT-32), as stated."""
    return compact(seller.get("vat_id")) or seller.get("tax_registration_id") or None


@frappe.whitelist(methods=["POST"])
def record_tax_id(intake: str) -> None:
    """The e-invoice's tax ID recorded for the intake's supplier, which has none
    (REQ-003-PRS-F011)."""
    doc = frappe.get_doc(DOCTYPE, intake)
    doc.check_permission("write")
    value = tax_id_offer(doc)
    if value is None and _tax_id(_seller(doc)) is None:
        frappe.throw(_("There is no tax ID to record for the intake's supplier."))
    if value is None:
        frappe.throw(
            _(
                "The tax ID is recorded only while the intake waits or has its draft for its "
                "supplier, and while no other supplier holds it."
            )
        )
    supplier = frappe.get_doc("Supplier", doc.supplier)
    supplier.tax_id = purchase_invoice.as_data(value)
    supplier.save()


@frappe.whitelist(methods=["POST"])
def create_supplier(intake: str) -> str:
    """A supplier created by the operator from the e-invoice, the intake's supplier from then
    on: its name (BT-27), as tax ID its VAT identifier (BT-31), else its tax number (BT-32), its
    address (BG-5) where it has the parts ERPNext requires, and no bank account; what the address
    lacks is said on the intake (REQ-003-PRS-F012)."""
    doc = _changeable(intake, _create_supplier_refusal)
    seller = _seller(doc)
    # Text from the e-invoice without tags (REQ-003-PRS-NF004).
    fields = {
        name: purchase_invoice.as_data(value) if isinstance(value, str) else value
        for name, value in read_address_fields(seller).items()
    }
    missing = [
        _("no street") if not fields["address_line1"] else None,
        _("no city") if not fields["city"] else None,
    ]
    country = None
    if code := seller.get("country_code"):
        try:
            country = codes.country_for(str(code))
        except MappingError:
            missing.append(_("no country for the code {0}").format(_text(code)))
    else:
        missing.append(_("no country"))
    name = purchase_invoice.as_data(seller["name"])
    tax_id = _tax_id(seller)
    supplier = frappe.get_doc(
        {
            "doctype": "Supplier",
            "supplier_name": name,
            "supplier_type": "Company",
            "tax_id": purchase_invoice.as_data(tax_id) if tax_id else None,
            "country": country,
        }
    )
    # Named after the supplier's name where ERPNext names suppliers so; Frappe takes no `<` or
    # `>` in a record's name.
    record = _UNNAMEABLE.sub("_", name)
    set_name = None
    if frappe.defaults.get_global_default("supp_master_name") == "Supplier Name":
        set_name = _free_name("Supplier", record) or (record if record != name else None)
    supplier.insert(set_name=set_name)
    if missing := [part for part in missing if part]:
        note = _("The supplier was created without an address: the e-invoice gives {0}.")
        lines = [doc.warnings, note.format(", ".join(missing))]
        doc.warnings = "\n".join(line for line in lines if line)
    else:
        frappe.get_doc(
            {
                "doctype": "Address",
                # Frappe names the address after its title and type, in 140 characters.
                "address_title": record[:_ADDRESS_TITLE],
                "address_type": "Billing",
                **fields,
                "country": country,
                "links": [{"link_doctype": "Supplier", "link_name": supplier.name}],
            }
        ).insert()
    doc.supplier = supplier.name
    _save(doc)
    return supplier.name


def _split_off(
    doc: Document,
    e_invoice: list[_Found],
    kept: list[Document],
    deadline: float,
) -> Document:
    """A further e-invoice of an e-mail: an intake of its own, with the e-mail's sender, subject
    and date, its files moved there from `doc` (REQ-003-PRS-F004)."""
    rows = [item[0] for item in e_invoice]
    moved = {id(row) for row in rows}
    new = frappe.get_doc(
        {
            "doctype": DOCTYPE,
            "status": "Received",
            # Being read, as `doc` is, until its draft step ends.
            "reading_started": doc.reading_started,
            **{field: doc.get(field) for field in _EMAIL},
            "files": [
                {
                    "file": row.file,
                    "file_name": row.file_name,
                    "result": row.result,
                    "e_invoice": row.e_invoice,
                }
                for row in rows
            ],
        }
    )
    _insert(new, ignore_permissions=True)
    for row in rows:
        frappe.db.set_value("File", row.file, "attached_to_name", new.name)
    doc.set("files", [row for row in doc.files if id(row) not in moved])
    _settle(new, e_invoice, kept, deadline)
    _save(new, ignore_permissions=True)
    return new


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


def _cut(text: str, length: int) -> str:
    return text if len(text) <= length else text[: length - 1] + "…"


def _shown(value: object) -> str | None:
    """A name or number from a received file as the intake's own fields show it: cut to
    `_SHOWN` characters, and its markup escaped."""
    if value is None:
        return None
    return _cut(str(value), _SHOWN).translate(_MARKUP)


def _text(value: object) -> str:
    """Any other text from a received file or about it, as `_shown`, cut to `_TEXT`."""
    return _cut(str(value), _TEXT).translate(_MARKUP)


# The reading's own words, each with the pattern of what it says, its values in place of the
# placeholders.
_READING_SAID = tuple(
    (said, re.compile(re.escape(said).replace(re.escape("{0}"), "(.*)"), re.DOTALL))
    for said in texts.READING
)


def _reading_said(text: str) -> str:
    """A text of the reading's in the language of whoever stores it: its own words translated,
    Haflinger's reason as Haflinger wrote it (REQ-001-PRS-NF004)."""
    for said, pattern in _READING_SAID:
        if match := pattern.fullmatch(text):
            return _(said).format(*match.groups())
    return text


def _said(error: Exception) -> str:
    """What the reading's error says, as `_text`, in the language of whoever stores it."""
    return _text(_reading_said(str(error)))


def _store(
    doc: Document,
    read_file: reading.Read,
    kept: list[Document],
    deadline: float,
    *,
    keep_held: bool = True,
) -> None:
    """What was read, and its findings (REQ-003-PRS-F001, REQ-003-PRS-F006), and the files the
    e-invoice holds where `keep_held`, up to `_HELD_FILES` and until `deadline`
    (REQ-003-PRS-F009)."""
    values = read_file.values
    doc.seller_name = _shown(values.get("seller", {}).get("name"))
    doc.invoice_number = _shown(values.get("number"))
    doc.invoice_date = values.get("issue_date")
    doc.read_values = json.dumps(values, ensure_ascii=False)
    # A draft without lines holds some terms in other fields (REQ-003-PRS-F029).
    without_lines = not values.get("lines")
    for finding in _listed(read_file.findings):
        doc.append("findings", _finding(finding, without_lines=without_lines))
    held_files = read_file.held if keep_held else ()
    stopped = None
    for number, held in enumerate(held_files, start=1):
        if number > _HELD_FILES:
            stopped = _("not kept: more than {0} files").format(_HELD_FILES)
        elif time.monotonic() >= deadline:
            stopped = _("not kept: the reading's time is up")
        if stopped:
            further = len(held_files) - number + 1
            doc.append(
                "held_files",
                {"file_name": _("Further files: {0}").format(further), "result": stopped},
            )
            break
        doc.append("held_files", _keep(doc, held, number, kept))


def _listed(findings: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """The findings, at most `_FINDINGS` of each list, each list with more followed by a finding
    that counts the rest, and how many of them block, flagged as the most severe of them
    (REQ-003-PRS-F006)."""
    listed: list[dict[str, Any]] = []
    counted: dict[object, int] = {}
    rest: dict[object, list[object]] = {}
    for finding in findings:
        key = finding.get("list")
        counted[key] = counted.get(key, 0) + 1
        if counted[key] <= _FINDINGS:
            listed.append(finding)
        else:
            rest.setdefault(key, []).append(finding.get("flag"))
    # After the last of its list shown, from the last list on, so that the places stay.
    last = {finding.get("list"): index for index, finding in enumerate(listed)}
    for key in sorted(rest, key=lambda key: last[key], reverse=True):
        flags = rest[key]
        text = (
            _("1 further finding")
            if len(flags) == 1
            else _("{0} further findings").format(len(flags))
        )
        further = {
            "list": key,
            "flag": min(flags, key=_rank),
            "text": text,
            "further": len(flags),
            "further_blocking": sum(flag in _BLOCKING for flag in flags),
        }
        listed.insert(last[key] + 1, further)
    return listed


def _rank(flag: object) -> int:
    return _SEVERITY.index(flag) if flag in _SEVERITY else len(_SEVERITY)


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


def _finding(finding: dict[str, Any], *, without_lines: bool = False) -> dict[str, object]:
    text = finding.get("text")
    if isinstance(text, str):
        text = _reading_said(text)
    if finding.get("flag") == "no verdict":
        text = _("No verdict: {0}").format(text)
    return {
        "list": finding.get("list"),
        "further": finding.get("further", 0),
        "further_blocking": finding.get("further_blocking", 0),
        "flag": _shown(finding.get("flag")),
        "rule": _shown(finding.get("rule")),
        "text": _text(text or ""),
        "terms": _text(", ".join(finding.get("terms") or ())),
        # The draft's fields that hold its terms (REQ-003-PRS-F006).
        "fields": _text(
            ", ".join(
                purchase_invoice.term_labels(
                    finding.get("terms") or (), _, without_lines=without_lines
                )
            )
        ),
        "location": _text(finding.get("location") or ""),
    }


DRAFT_MADE = "Draft made"
# The flags of a blocking finding (REQ-001, Terms), and "no verdict" (REQ-003-PRS-F006).
_BLOCKING = ("fatal", "error", "no verdict")
PURCHASE_INVOICE = "Purchase Invoice"
PURCHASE_TAXES = "Purchase Taxes and Charges Template"
ITEM_TAX = "Item Tax Template"


def _drafts_at_once(doc: Document) -> bool:
    """Whether reading makes the intake's draft: nothing makes it wait (REQ-003-PRS-F015)."""
    return doc.status == "Waiting" and _written(doc.reason, NO_DRAFT_YET)


def _draft_at_once(doc: Document) -> None:
    """The draft made by reading, where nothing makes the intake wait (REQ-003-PRS-F015). An
    error it doesn't expect costs the draft alone: it is logged, and the intake waits with what
    was read; the end of the job's time is raised again."""
    if not _drafts_at_once(doc):
        return
    frappe.db.savepoint("haflinger_intake_draft_step")
    kept_files: list[Document] = []
    try:
        make_draft(doc, kept_files=kept_files)
        _save(doc, ignore_permissions=True)
    except Exception as error:  # the e-invoice read is kept (REQ-003-PRS-F002)
        # Rolling back to a savepoint leaves the kept files written on disk; a database that
        # ended the transaction took the savepoint, and the committed reading stays.
        _remove(kept_files)
        _roll_back("haflinger_intake_draft_step")
        frappe.log_error(title=_("Making the draft of {0} stopped").format(doc.name))
        _wait_after_error(doc.name, _(DRAFT_STOPPED))
        if isinstance(error, BaseTimeoutException):
            raise


def _wait_after_error(intake: str, reason: str) -> None:
    """The intake, as committed with what was read, waiting for the reason."""
    fresh = frappe.get_doc(DOCTYPE, intake)
    fresh.flags.from_reading = True
    _wait_for_draft(fresh, reason)
    _save(fresh, ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def create_draft(intake: str) -> None:
    """The draft made by the operator, of an intake waiting with its company and supplier, also
    for a known invoice number, PDF and XML that differ, or another type code, which gives an
    invoice once the intake's reason names it; before, the intake waits naming it
    (REQ-003-PRS-F014, REQ-003-PRS-F015)."""
    doc = _changeable(intake, _create_draft_refusal)
    make_draft(doc, by_operator=True)
    _save(doc)


# More rates rounded than this are said in one line; more lines left out are named so far.
_ROUNDED_LISTED = 5


def make_draft(
    doc: Document, *, by_operator: bool = False, kept_files: list[Document] | None = None
) -> None:
    """The purchase invoice draft of the intake, with its kept e-invoice files, each added to
    `kept_files`: Draft made; or Waiting, with what the draft can't take, a unit to pick, or
    ERPNext's message (REQ-003-PRS-F015, REQ-003-PRS-F016). The notes on the draft replace
    those of a draft made before, and go on the draft with the intake's warnings."""
    # The operator makes an invoice of a type code the draft doesn't take once the intake's
    # reason names it, not before: an intake that waited for more, or whose draft was deleted,
    # names it at the first Create draft. Where a later wait, as a unit to pick, replaced that
    # reason, or a release reworded it, the next Create draft names it again: one click more,
    # for a rare invoice, rather than a field that keeps the operator's word.
    any_type = by_operator and _type_code_named(doc.draft_reason)
    doc.draft_reason = doc.draft_warnings = None
    try:
        invoice = purchase_invoice.invoice_of_read(json.loads(doc.read_values))
        if invoice.currency_code:
            codes.currency_for(invoice.currency_code, term="BT-5", field="Currency")
        draft = purchase_invoice.to_draft(
            invoice, _precisions(invoice.currency_code), any_type=any_type
        )
    except MappingError as error:
        _wait_for_draft(doc, _("the draft can't take: {0}").format(_described(error)))
        return
    items = [_item(line, doc.supplier) for line in draft.lines]
    uoms = _units(doc, draft, items)
    if uoms is None:
        return
    taxes = _taxes(doc.company, draft)
    values = _draft_values(doc, draft, items, uoms, taxes)
    made = _insert_draft(doc, values)
    if made is None:
        return
    invoice_doc, notes = made
    notes += _taxes_erpnext_changed(invoice_doc, taxes, doc.read_values or "{}")
    notes = taxes.notes + notes + _amounts_otherwise(invoice_doc, draft)
    notes += _without_items(invoice_doc) + _unconverted(invoice_doc)
    notes += left_out_notes(draft.left_out)
    if draft.schedule_warning:
        notes.append(draft.schedule_warning.said(_))
    _keep_e_invoices(doc, invoice_doc, kept_files)
    # The mapping's own notes first, as that the e-invoice states no lines.
    notes = [note.said(_) for note in draft.notes] + _rounded(draft.reports) + notes
    # Each note escaped, as it may name what the e-invoice says.
    doc.draft_warnings = _cut("\n".join(_text(note) for note in notes), _TEXT) or None
    shown = [line for line in (doc.warnings, doc.draft_warnings) if line]
    if shown:
        # The intake's fields hold their text escaped already.
        invoice_doc.add_comment("Comment", "<br>".join(shown).replace("\n", "<br>"))
    doc.purchase_invoice = invoice_doc.name
    doc.status, doc.reason = DRAFT_MADE, _text(invoice_doc.name)


def _amounts_otherwise(invoice: Document, draft: purchase_invoice.Draft) -> list[str]:
    """A note per line whose amount ERPNext computed otherwise than the e-invoice's net amount
    (BT-131) the line's rate should give, as ERPNext's floating point arithmetic can round a half
    cent the other way, for the reviewer to check the rate (REQ-003-PRS-F027)."""
    notes = []
    for row, line in zip(invoice.items, draft.lines, strict=True):
        if line.net_amount is None:
            continue
        df = row.meta.get_field("amount")
        amount = from_stored(
            row.amount or 0, get_field_precision(df, doc=row), term="BT-131", field=df.label
        )
        if amount != line.net_amount:
            note = _(
                "line {0}: ERPNext computes its amount as {1}, the e-invoice states {2} (BT-131); "
                "check the rate"
            )
            notes.append(note.format(row.idx, amount, line.net_amount))
    return notes


def _without_items(invoice: Document) -> list[str]:
    """A note naming the lines without an item, and the account ERPNext books them to, for the
    reviewer to set an item or another account (REQ-003-PRS-F015)."""
    rows = [row for row in invoice.items if not row.item_code]
    if not rows:
        return []
    numbers = ", ".join(str(row.idx) for row in rows)
    accounts = ", ".join(sorted({row.expense_account or "-" for row in rows}))
    if len(rows) == 1:
        note = _("line {0} has no item: ERPNext books it to {1}; set an item or another account")
    else:
        note = _("lines {0} have no item: ERPNext books them to {1}; set items or other accounts")
    return [note.format(numbers, accounts)]


def left_out_notes(names: tuple[str, ...]) -> list[str]:
    """The note naming the lines of text left out of the draft, the first `_ROUNDED_LISTED` by
    their item names and the number of further ones (REQ-003-PRS-F015)."""
    if not names:
        return []
    named = "; ".join(names[:_ROUNDED_LISTED])
    if len(names) > _ROUNDED_LISTED:
        named += "; " + _("{0} further").format(len(names) - _ROUNDED_LISTED)
    return [_("left out of the draft, as their quantity and amount are 0: {0}").format(named)]


def _unconverted(invoice: Document) -> list[str]:
    """A note per line whose item has neither its unit as stock unit nor a conversion for it,
    which ERPNext then counts as one of the stock unit, for the reviewer to check its quantity
    (REQ-003-PRS-F027)."""
    notes = []
    units: dict[str, set[str]] = {}
    for row in invoice.items:
        if not row.item_code or row.uom == row.stock_uom or flt(row.conversion_factor) != 1:
            continue
        if row.item_code not in units:
            units[row.item_code] = _item_units(row.item_code)
        if row.uom in units[row.item_code]:
            continue
        note = _(
            "line {0}: its item {1} has no conversion from {2} to its stock unit {3}, so ERPNext "
            "counts 1 {2} as 1 {3}: check the quantity, or add the conversion to the item"
        )
        notes.append(note.format(row.idx, row.item_code, row.uom, row.stock_uom))
    return notes


def _taxes_erpnext_changed(invoice: Document, taxes: _Taxes, read_values: str) -> list[str]:
    """Where ERPNext set an item's own item tax template, or its rates, over the one the app
    chose, a note per line; where it added tax rows for the templates' accounts and the VAT then
    differs from the e-invoice's, a note naming its setting (REQ-003-PRS-F020)."""
    notes = []
    for number, (row, chosen) in enumerate(
        zip(invoice.items, taxes.line_templates, strict=True), start=1
    ):
        if not row.item_code:
            continue
        # As ERPNext works the rates out: the invoice's tax rows', then the template's.
        rates = get_item_tax_map(doc=invoice, tax_template=chosen, as_json=False)
        set_rates = json.loads(row.item_tax_rate or "{}")
        if row.item_tax_template != chosen or set_rates != rates:
            note = _(
                "line {0}: ERPNext set the item tax template or rates of its item ({1}) where the "
                "VAT category of the e-invoice gives {2}: check its VAT"
            )
            notes.append(note.format(number, row.item_tax_template or "-", chosen or "-"))
    added = any(row.get("set_by_item_tax_template") for row in invoice.taxes)
    if added and _total_differences(invoice, read_values, terms=_VAT_TERMS):
        note = _(
            "ERPNext added tax rows for the item tax templates' accounts ({0}, {1}): check the VAT"
        )
        setting = _("Automatically add Taxes and Charges from Item Tax Template")
        notes.append(note.format(setting, _("Accounts Settings")))
    return notes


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


def _save(doc: Document, **kwargs: Any) -> Document:
    """The intake saved by the app, which alone writes what it recorded (REQ-003-PRS-NF002),
    without a version, which would copy what was read, the user's changes alone kept."""
    doc.flags.by_app = True
    kwargs.setdefault("ignore_version", True)
    try:
        return doc.save(**kwargs)
    finally:
        doc.flags.by_app = False


def _insert(doc: Document, **kwargs: Any) -> Document:
    """The intake made by the app, from an upload or an e-mail (REQ-003-PRS-NF002)."""
    doc.flags.by_app = True
    try:
        return doc.insert(**kwargs)
    finally:
        doc.flags.by_app = False


def what_was_received(doc: Document) -> None:
    """A save not by the app changes no value, row or table of the intake that the form shows
    read-only, for the Administrator too, the units' picks too once the intake doesn't wait
    (REQ-003-PRS-NF002), and no intake is made other than by upload and e-mail
    (REQ-003-PRS-NF003): refused, naming what it changes. Before the intake's own `validate`,
    which works out values of its own from the user's choice."""
    if doc.flags.by_app:
        return
    if doc.is_new():
        # Frappe makes the intake of an e-mail it receives (`email_append_to`) with these flags,
        # which no insert through the form or the API sets, and with its sender and subject
        # alone; a web form or an import sets them too, and may set more.
        if not (doc.flags.ignore_mandatory and doc.flags.ignore_permissions):
            frappe.throw(_("Intakes are made by upload and by e-mail."))
        besides = ("email_sender", "email_subject")
        _refuse_changes(doc, frappe.new_doc(DOCTYPE), waiting=False, besides=besides)
        return
    before = doc.get_doc_before_save()
    if before is not None:
        _refuse_changes(doc, before, waiting=before.status == "Waiting")


def _refuse_changes(
    doc: Document, before: Document, *, waiting: bool, besides: Iterable[str] = ()
) -> None:
    """Refused, naming each field, where the intake differs from `before` in what the app
    alone writes, other than the fields `besides`."""
    changed = [
        _(df.label or df.fieldname)
        for df in doc.meta.fields
        # Frappe counts a table among the fields without a value of their own.
        if (df.fieldtype in table_fields or df.fieldtype not in no_value_fields)
        and df.fieldname not in besides
        and _recorded(doc, df, waiting) != _recorded(before, df, waiting)
    ]
    if changed:
        note = _("The app alone records these values of the intake: {0}")
        frappe.throw(note.format(", ".join(changed)))


def _recorded(doc: Document, df: Any, waiting: bool) -> object:
    """What of the field the app alone writes: a read-only field's value; of a table, each
    row's values, or, where the user picks in it while the intake waits, its read-only ones."""
    if df.fieldtype in table_fields:
        child = frappe.get_meta(df.options)
        columns = [
            field.fieldname
            for field in child.fields
            if field.fieldtype not in no_value_fields
            and (df.read_only or field.read_only or not waiting)
        ]
        return [_values(row, columns) for row in doc.get(df.fieldname) or []]
    return _values(doc, [df.fieldname]) if df.read_only else None


def _values(doc: Document, fields: list[str]) -> tuple:
    """The fields' values as stored, an empty one as `None`."""
    stored = doc.get_valid_dict(convert_dates_to_str=True)
    return tuple(
        stored.get(field) if stored.get(field) not in ("", None) else None for field in fields
    )


def _rounded(reports: tuple[MappingError, ...]) -> list[str]:
    if len(reports) <= _ROUNDED_LISTED:
        return [_described(report) for report in reports]
    note = _("{0} rates rounded (BT-131, Rate), the first in row {1}")
    return [note.format(len(reports), reports[0].row)]


def _precisions(currency: str | None) -> purchase_invoice.Precisions:
    """The precisions of the draft's number fields, its amounts' in the invoice's currency, and
    the site's rounding method."""
    item = frappe.get_meta("Purchase Invoice Item")
    header = frappe.get_meta(PURCHASE_INVOICE)
    return purchase_invoice.Precisions(
        rate=get_field_precision(item.get_field("rate"), currency=currency),
        quantity=get_field_precision(item.get_field("qty")),
        amount=get_field_precision(header.get_field("discount_amount"), currency=currency),
        line_amount=get_field_precision(item.get_field("amount"), currency=currency),
        # As ERPNext rounds the line's amount it computes (REQ-003-PRS-F027).
        rounding=frappe.get_system_settings("rounding_method") or DEFAULT_ROUNDING,
    )


def _described(error: MappingError) -> str:
    """The mapping's refusal or report in the user's language, with the business term, field and
    row it names (REQ-001-PRS-NF004)."""
    where = ", ".join(
        part
        for part in (
            error.term,
            _(error.field).strip() if error.field else None,
            _("Row {0}").format(error.row) if error.row else None,
        )
        if part
    )
    reason = error.said(_)
    return f"{reason} ({where})" if where else reason


def _wait_for_draft(doc: Document, reason: str) -> None:
    doc.draft_reason = _text(reason)
    doc.status = "Waiting"
    doc.reason = waiting_reason(doc)


def _item(line: purchase_invoice.DraftLine, supplier: str) -> str | None:
    """The line's item: by the seller's item identifier (BT-155) among the supplier's part
    numbers, else by the buyer's (BT-156) among the item codes, else by the standard identifier
    (BT-157) among the barcodes, each compared exactly and only where it finds one item that
    isn't disabled, is a purchase item and has no variants; the next step only where one finds
    none of those, and no item where it finds several (REQ-003-PRS-F017)."""
    steps = (
        ("Item Supplier", {"supplier": supplier}, "supplier_part_no", line.supplier_part_no),
        ("Item", {}, "name", line.buyer_item_id),
        ("Item Barcode", {}, "barcode", line.gtin),
    )
    for doctype, filters, field, value in steps:
        if not value:
            continue
        if doctype == "Item":
            # The database compares names without regard to case or trailing spaces.
            found = [value] if frappe.db.get_value("Item", value, "name") == value else []
        else:
            # A part number as the draft holds it, or as one learnt before held it
            # (REQ-003-PRS-NF004).
            values = {value, value.replace("&lt;", "<")}
            rows = frappe.get_all(
                doctype,
                filters={**filters, field: ["in", sorted(values)], "parenttype": "Item"},
                fields=[field, "parent"],
            )
            found = sorted({row.parent for row in rows if row.get(field) in values})
        if not found:
            continue
        # Only items that don't count: the step found none.
        if usable := _counting(found):
            return usable[0] if len(usable) == 1 else None
    return None


def _counting(items: list[str]) -> list[str]:
    """The items a line may be recognized as: not disabled, purchase items, without variants
    (REQ-003-PRS-F017)."""
    if not items:
        return []
    return frappe.get_all(
        "Item",
        filters={"name": ["in", items], "disabled": 0, "is_purchase_item": 1, "has_variants": 0},
        pluck="name",
    )


def _units(
    doc: Document, draft: purchase_invoice.Draft, items: list[str | None]
) -> list[str | None] | None:
    """Each line's unit of measure: the one unit that carries its code, else, of several, the
    one that is the line's item's stock unit or one of its conversion units, else the one the
    operator picked for the code; a charge's none, for ERPNext's Default Stock UOM. None where a
    code is left with none or several, for which the intake waits with a row to pick it in
    (REQ-003-PRS-F027)."""
    # The codes as the intake shows them, escaped and cut, as they come from the file.
    picked = {row.unit_code: row.uom for row in doc.units if row.uom}
    carrying: dict[str, list[str]] = {}
    own: dict[str, set[str]] = {}
    uoms: list[str | None] = []
    unresolved: dict[str, list[str]] = {}
    for line, item_code in zip(draft.lines, items, strict=True):
        code = line.unit_code
        if code is None:
            uoms.append(None)
            continue
        if code not in carrying:
            carrying[code] = codes.uoms_for(code)
        candidates = carrying[code]
        if len(candidates) > 1 and item_code:
            if item_code not in own:
                own[item_code] = _item_units(item_code)
            candidates = [uom for uom in candidates if uom in own[item_code]] or candidates
        if len(candidates) == 1:
            uoms.append(candidates[0])
        elif _shown(code) in picked:
            uoms.append(picked[_shown(code)])
        else:
            unresolved.setdefault(code, candidates)
            uoms.append(None)
    if not unresolved:
        return uoms
    rows = {row.unit_code: row for row in doc.units}
    for code in unresolved:
        name = _text(codes.code_name(codes.UNITS, code) or "") or None
        if _shown(code) not in rows:
            doc.append("units", {"unit_code": _shown(code), "unit_name": name})
        elif not rows[_shown(code)].unit_name:
            # A row from before the name was shown.
            rows[_shown(code)].unit_name = name
    named = "; ".join(
        f"{codes.named(codes.UNITS, code)}: {', '.join(candidates) if candidates else _no_unit()}"
        for code, candidates in unresolved.items()
    )
    _wait_for_draft(doc, _unit_reason(named))
    return None


def _no_unit(lang: str | None = None) -> str:
    return _("no unit carries it", lang=lang)


def _unit_template(lang: str | None = None) -> str:
    return _("a unit to pick for {0}", lang=lang)


def _unit_reason(named: str) -> str:
    """The reason an intake waits for units to pick, naming the codes and their units."""
    return _unit_template().format(named)


def _item_units(item_code: str) -> set[str]:
    stock_uom = frappe.db.get_value("Item", item_code, "stock_uom")
    conversions = frappe.get_all(
        "UOM Conversion Detail", filters={"parenttype": "Item", "parent": item_code}, pluck="uom"
    )
    return {stock_uom, *conversions}


@dataclass(frozen=True)
class _Taxes:
    """The draft's purchase taxes template, each line's item tax template, and why one is
    missing."""

    template: str | None
    line_templates: list[str | None]
    notes: list[str]


# The categories whose VAT the buyer owes at a rate the e-invoice doesn't state, as 0 %.
_BUYER_OWES = ("AE", "K")


def _taxes(company: str, draft: purchase_invoice.Draft) -> _Taxes:
    """The company's purchase taxes template linked to the VAT category of the main VAT group,
    of several, within `S`, the one holding its rate; each line's item tax template, where its
    category differs from that group or, within `S`, that template doesn't hold its rate,
    linked to its category and, within `S`, holding its rate. Where none fits, or several, none,
    with a note naming the category and rate; a line in `AE` or `K` under a template holding no
    rate but 0 gets none, with a note that the reviewer chooses it; lines in `AE` or `K` beside
    others, a note that the reviewer checks each line's (REQ-003-PRS-F020)."""
    notes: list[str] = []
    found: dict[tuple[str, str, Decimal | None], str | None] = {}

    named: dict[str, str] = {}

    def template(doctype: str, category: str, rate: Decimal | None) -> str | None:
        key = (doctype, category, rate)
        if key not in found:
            found[key] = _template(doctype, company, category, rate, notes)
        return found[key]

    def shown(category: str) -> str:
        """The category with its name, looked up once for all lines."""
        if category not in named:
            named[category] = _category(category)
        return named[category]

    main = draft.vat_category
    purchase = template(PURCHASE_TAXES, main, draft.vat_rate) if main else None
    held = _rates(PURCHASE_TAXES, purchase) if purchase else set()
    line_templates: list[str | None] = []
    for line in draft.lines:
        category, rate = line.vat_category, line.vat_rate
        if not category or (category == main and (category != "S" or rate in held)):
            if category in _BUYER_OWES and purchase and not held - {Decimal(0)}:
                note = _(
                    "{0} lines at {1} %: the reviewer chooses the item tax template for the VAT "
                    "the buyer owes"
                )
                notes.append(note.format(shown(category), "-" if rate is None else rate))
            line_templates.append(None)
            continue
        line_templates.append(template(ITEM_TAX, category, rate))
    # One purchase template books either the VAT the buyer owes or the other: lines of both
    # leave the reviewer to check each line's item tax template.
    categories = {line.vat_category for line in draft.lines if line.vat_category}
    owed = sorted(categories & set(_BUYER_OWES))
    if owed and categories - set(_BUYER_OWES):
        mixed = _(
            "The e-invoice mixes VAT the buyer owes, in {0}, with other VAT: check each line's "
            "item tax template"
        )
        notes.append(mixed.format(", ".join(shown(category) for category in owed)))
    return _Taxes(purchase, line_templates, list(dict.fromkeys(notes)))


def _category(code: str) -> str:
    """A VAT category with its name, for the notes (REQ-003-PRS-F020)."""
    return codes.named(codes.VAT_CATEGORIES, code)


def _rates(doctype: str, name: str) -> set[Decimal]:
    """The rates the template's rows hold, as ERPNext keeps them (REQ-001-PRS-NF001)."""
    child, field = (
        ("Purchase Taxes and Charges", "rate")
        if doctype == PURCHASE_TAXES
        else ("Item Tax Template Detail", "tax_rate")
    )
    precision = get_field_precision(frappe.get_meta(child).get_field(field))
    rows = frappe.get_all(child, filters={"parenttype": doctype, "parent": name}, pluck=field)
    return {
        rate
        for value in rows
        if (rate := from_stored(value, precision, term="BT-119", field=field)) is not None
    }


def _template(
    doctype: str, company: str, category: str, rate: Decimal | None, notes: list[str]
) -> str | None:
    """The company's one enabled template of the doctype linked to the category; within `S`,
    an item tax template, or one of several purchase templates, holding the rate. Of several
    purchase templates, the company's default among those holding the rate, or, where none
    holds it, among those that hold no rate other than 0. Else None, with a note."""
    linked = codes.templates_for(doctype, category)
    filters = {"name": ["in", linked], "company": company, "disabled": 0}
    default: set[str] = set()
    if doctype == PURCHASE_TAXES and linked:
        default = set(frappe.get_all(doctype, filters={**filters, "is_default": 1}, pluck="name"))
    names = frappe.get_all(doctype, filters=filters, pluck="name") if linked else []
    holding = names
    if category == "S" and (doctype == ITEM_TAX or len(names) > 1):
        holding = [name for name in names if rate in _rates(doctype, name)]
    if len(holding) == 1:
        return holding[0]
    # Where none holds the rate, as in ERPNext's German setup, only one at 0 %, as its rates are
    # the item tax templates'.
    zero = {Decimal(0)}
    candidates = holding or [name for name in names if not _rates(doctype, name) - zero]
    defaults = [name for name in candidates if name in default]
    if len(defaults) == 1:
        return defaults[0]
    shown_rate = "-" if rate is None else rate
    if not names:
        note = _("{0}: none is linked to the VAT category {1} at {2} %, so the field is empty")
        notes.append(note.format(_(doctype), _category(category), shown_rate))
    elif not holding:
        note = _("{0}: {1} are linked to the VAT category {2}, none holds {3} %")
        notes.append(note.format(_(doctype), ", ".join(names), _category(category), shown_rate))
    else:
        note = _("{0}: {1} fit the VAT category {2} at {3} %, so the field is empty")
        notes.append(note.format(_(doctype), ", ".join(holding), _category(category), shown_rate))
    return None


def _draft_values(
    doc: Document,
    draft: purchase_invoice.Draft,
    items: list[str | None],
    uoms: list[str | None],
    taxes: _Taxes,
) -> dict[str, Any]:
    account = frappe.get_cached_value("Company", doc.company, "default_expense_account")
    stock_uom = frappe.db.get_single_value("Stock Settings", "stock_uom")
    # The template's rows, which the item tax rates are worked out with.
    tax_rows = _get_taxes_and_charges(PURCHASE_TAXES, taxes.template) if taxes.template else []
    lines = []
    for line, item_code, uom, item_tax in zip(
        draft.lines, items, uoms, taxes.line_templates, strict=True
    ):
        values = {
            "item_code": item_code,
            # The app's own name for a line, in the user's language.
            "item_name": purchase_invoice.as_data(line.named.said(_))
            if line.named
            else line.item_name,
            "description": purchase_invoice.as_html(line.named.said(_))
            if line.named
            else line.description,
            "haflinger_supplier_part_no": line.supplier_part_no,
            "haflinger_delivery_note": line.delivery_note,
            "haflinger_delivery_note_date": line.delivery_note_date,
            "qty": float(line.qty),
            "uom": uom or stock_uom,
            "rate": float(line.rate),
            # A recognized item's price list doesn't replace the e-invoice's rate.
            "price_list_rate": float(line.rate),
            "item_tax_template": item_tax,
        }
        if item_tax:
            values["item_tax_rate"] = get_item_tax_map(
                doc={"company": doc.company, "taxes": tax_rows}, tax_template=item_tax
            )
        if not item_code:
            # A line without an item takes the company's Default Cost of Goods Sold Account, and
            # its unit as its stock unit, so that ERPNext takes a part of it (REQ-003-PRS-F015).
            values["expense_account"] = account
            values["stock_uom"], values["conversion_factor"] = values["uom"], 1
        lines.append(values)
    values: dict[str, Any] = {
        "doctype": PURCHASE_INVOICE,
        "company": doc.company,
        "supplier": doc.supplier,
        "bill_no": draft.bill_no,
        "bill_date": draft.bill_date,
        "due_date": draft.due_date,
        "currency": draft.currency,
        "is_return": int(draft.is_return),
        "remarks": _remarks(draft),
        "taxes_and_charges": taxes.template,
        # The template's rows, as the form fetches them; ERPNext adds the item tax templates'
        # accounts where the site's setting says so (`_try_insert`).
        "taxes": tax_rows,
        # Pricing rules don't change the e-invoice's rates (REQ-003-PRS-F017).
        "ignore_pricing_rule": 1,
        "items": lines,
    }
    if draft.discount_amount is not None:
        values["apply_discount_on"] = "Net Total"
        values["discount_amount"] = float(draft.discount_amount)
    if draft.schedule:
        # Each term's amount as stated, without a discount (REQ-003-PRS-F025); ERPNext then sets
        # the latest row's due date as the invoice's.
        values["payment_schedule"] = [
            {
                "due_date": row.due_date,
                "payment_amount": float(row.amount),
                "description": row.description,
            }
            for row in draft.schedule
        ]
    return values


def _remarks(draft: purchase_invoice.Draft) -> str | None:
    """The draft's remarks, after ERPNext's own, which it writes only into empty remarks and its
    ledger entries take (REQ-003-PRS-F015); none where the draft has none, for ERPNext to
    write."""
    remarks = "\n".join(remark.said(_) for remark in draft.remarks) or None
    if not remarks or not draft.bill_no:
        return remarks
    against = _("Against Supplier Invoice {0}").format(draft.bill_no)
    if draft.bill_date:
        against += " " + _("dated {0}").format(formatdate(draft.bill_date))
    return f"{against}\n{remarks}"


def _insert_draft(doc: Document, values: dict[str, Any]) -> tuple[Document, list[str]] | None:
    """The draft inserted, with notes; where ERPNext refuses the payment schedule of the payment
    terms, or the e-invoice's due date (BT-9), it is inserted with ERPNext's own, and a note says
    so; where ERPNext refuses the draft, the intake waits with its message, and none remains
    (REQ-003-PRS-F015, REQ-003-PRS-F016)."""
    if values.get("payment_schedule"):
        try:
            made = _try_insert(values)
        except _Refused as refused:
            reason = refused.message
        else:
            # ERPNext takes rows up to 0.10 off its total; those the app keeps add up exactly.
            places = made.precision("grand_total")
            total = flt(made.rounded_total or made.grand_total, places)
            added = flt(sum(row.payment_amount for row in made.payment_schedule), places)
            if added == total:
                return made, []
            reason = _("they add up to {0}, the draft to {1}").format(added, total)
            # The insert undone, as `_try_insert` does where ERPNext refuses.
            frappe.db.rollback(save_point="haflinger_intake_draft")
        made_again = _insert_draft(doc, {**values, "payment_schedule": []})
        note = _(
            "ERPNext doesn't take the payment terms (BT-9, BT-X-275) as the payment schedule: "
            "{0}; the draft has its own"
        )
        if made_again is None:
            return None
        return made_again[0], [note.format(reason), *made_again[1]]
    due_date = values["due_date"]
    try:
        made = _try_insert(values)
    except _Refused as refused:
        if due_date is None:
            _wait_for_draft(doc, _("ERPNext refuses the draft: {0}").format(refused.message))
            return None
        try:
            made = _try_insert({**values, "due_date": None})
        except _Refused as again:
            _wait_for_draft(doc, _("ERPNext refuses the draft: {0}").format(again.message))
            return None
        note = _("ERPNext doesn't take the due date {0} (BT-9): {1}; the draft has its {2}")
        return made, [note.format(due_date, refused.message, made.due_date)]
    if due_date is not None and str(made.due_date) != str(due_date):
        note = _("ERPNext set the due date {0} for the due date {1} (BT-9)")
        return made, [note.format(made.due_date, due_date)]
    return made, []


class _Refused(Exception):  # noqa: N818 - ERPNext's verdict on the draft
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def _try_insert(values: dict[str, Any]) -> Document:
    """The purchase invoice inserted with the user's permissions; `_Refused`, with ERPNext's
    message as text, where it refuses, rolled back."""
    frappe.db.savepoint("haflinger_intake_draft")
    try:
        draft = frappe.get_doc(values)
        # As the form does, where Accounts Settings say so (REQ-003-PRS-F020).
        draft.append_taxes_from_item_tax_template()
        return draft.insert()
    except (frappe.ValidationError, frappe.PermissionError) as error:
        # ERPNext's refusal; anything else, as a database error, isn't one, and goes on.
        _roll_back("haflinger_intake_draft")
        message = _refusal_text(error)
        if isinstance(error, frappe.PermissionError):
            # The user it was made for: who queued the reading of a draft made at once, as the
            # uploader, or who clicked Create draft (REQ-003-PRS-F016).
            message = _("{0}, with the permissions of {1}").format(
                message.rstrip("."), frappe.session.user
            )
        raise _Refused(message) from None


def draft_deleted(invoice: Document, method: str | None = None) -> None:
    """Frappe's `after_delete` of a Purchase Invoice, once it is gone, so that it isn't a known
    invoice number: its intake waits again, "draft deleted", unless it is closed
    (REQ-003-PRS-F002)."""
    for name in frappe.get_all(DOCTYPE, filters={"purchase_invoice": invoice.name}, pluck="name"):
        doc = frappe.get_doc(DOCTYPE, name)
        doc.purchase_invoice = doc.draft_warnings = None
        doc.booked = 0
        doc.flags.from_reading = True
        # One closed with its cancelled purchase invoice stays closed.
        if doc.status != "Closed":
            _wait_for_draft(doc, _(DRAFT_DELETED))
        _save(doc, ignore_permissions=True)


def mark_booked(invoice: Document, method: str | None = None) -> None:
    """Frappe's `on_submit` and `on_cancel` of a Purchase Invoice: its intake, also of the
    invoice it amends, is booked while it is submitted (REQ-003-PRS-F001), and one closed is
    Draft made again (REQ-003-PRS-F002)."""
    found = _intake_of(invoice)
    if found is None:
        return
    booked = int(invoice.docstatus == 1)
    frappe.db.set_value(DOCTYPE, found[0], "booked", booked, update_modified=False)
    if booked and frappe.db.get_value(DOCTYPE, found[0], "status") == "Closed":
        # Closed to reject its cancelled invoice, which is booked after all.
        doc = frappe.get_doc(DOCTYPE, found[0])
        doc.status, doc.reason = DRAFT_MADE, _text(doc.purchase_invoice)
        _save(doc, ignore_permissions=True)
        note = _("Draft made again: the purchase invoice {0} is submitted after all.")
        doc.add_comment("Info", note.format(_text(invoice.name)))


def draft_onload(invoice: Document, method: str | None = None) -> None:
    """Frappe's `onload` of a Purchase Invoice made from an intake, or amended from one: its
    intake, the e-invoice's findings and the warnings of an account the supplier doesn't hold
    and of what is paid already (REQ-003-PRS-F006, REQ-003-PRS-F019, REQ-003-PRS-F024); the
    Skonto, and the warning while the schedule doesn't hold it (REQ-003-PRS-F025); and, until
    it is submitted, each of its totals that differs from the e-invoice's, with both
    values (REQ-003-PRS-F021). The notes and the totals are lines of the form's box, a line
    about a field of the invoice leading to it (REQ-003-PRS-F026). A check that can't be made
    says so, and never keeps the form from opening or saving."""
    found = _intake_of(invoice)
    if found is None:
        return
    name, read_values = found
    invoice.set_onload("haflinger_intake", name)
    # A link only for who may open the intake (REQ-003-PRS-NF001).
    readable = frappe.has_permission(DOCTYPE, "read", name)
    invoice.set_onload("haflinger_intake_readable", readable)
    notes = read_notes(read_values, invoice.supplier, invoice)
    made = _made_notes(name, invoice.name) if invoice.docstatus == 0 else []
    lines = [_box_line(invoice, note) for note in _findings_note(name)]
    if invoice.docstatus == 0 and not invoice.get(CHECKED) and _counted(name)[1]:
        if _may_change(invoice):
            note = _("tick it on the {0} tab once the blocking findings are checked")
            note = note.format(_("E-Invoice"))
        else:
            # The step is for who may take it, whom the line names.
            note = _("not ticked yet: the blocking findings are to be checked before the submit")
        lines.append(_box_line(invoice, note, CHECKED))
    lines += [_box_line(invoice, note) for note in made + notes.warnings]
    lines += [_box_line(invoice, note, "payment_schedule") for note in notes.schedule]
    invoice.set_onload("haflinger_notes", lines)
    # Not to add from a cancelled one, nor while its intake is closed, as for a rejected
    # invoice, also from an amendment made since (REQ-003-PRS-F019).
    rejected = invoice.docstatus == 2 or frappe.db.get_value(DOCTYPE, name, "status") == "Closed"
    accounts = offered(notes.unknown_accounts) if not rejected else []
    invoice.set_onload("haflinger_unknown_accounts", accounts)
    invoice.set_onload(
        "haflinger_banks", {account: notes.banks.get(account) for account in accounts}
    )
    invoice.set_onload("haflinger_skonto", notes.skonto)
    if invoice.docstatus != 0:
        return
    try:
        differences = _total_differences(invoice, read_values)
    except Exception as error:  # noqa: BLE001 - the form opens and saves whatever the check meets
        note = _("The totals couldn't be checked: {0}").format(_reason(error))
        invoice.set_onload("haflinger_totals", [_box_line(invoice, note)])
        return
    lines = [_box_line(invoice, text, field) for field, text in differences]
    invoice.set_onload("haflinger_totals", lines)


def _may_change(invoice: Document) -> bool:
    return frappe.has_permission(PURCHASE_INVOICE, "write", invoice)


def _box_line(invoice: Document, message: str, field: str | None = None) -> dict[str, Any]:
    """A line of the purchase invoice's box: one about the invoice's `field` begins with its
    label and leads to it, and names who may change the invoice where the user may not
    (REQ-003-PRS-F026). As text, which the form escapes."""
    df = frappe.get_meta(PURCHASE_INVOICE).get_field(field) if field else None
    if df is None:
        # Also a field the site lacks, as one removed, rather than a form that doesn't open.
        return {"field": None, "message": message, "target": None, "hint": None}
    hint = None
    if not _may_change(invoice):
        hint = _(texts.MAY_NOT_CHANGE).format(
            _(PURCHASE_INVOICE), _(texts.WHO_MAY[PURCHASE_INVOICE])
        )
    return {
        "field": _(df.label),
        "message": message,
        "target": {"doctype": PURCHASE_INVOICE, "name": invoice.name, "field": field},
        "hint": hint,
    }


def _made_notes(intake: str, invoice: str) -> list[str]:
    """The intake's warnings, and the notes of its draft as it was made, as text, which the
    form escapes, for the draft alone, not an amendment, which the reviewer made after them
    (REQ-003-PRS-F015)."""
    stored = frappe.db.get_value(
        DOCTYPE, intake, ["purchase_invoice", "warnings", "draft_warnings"], as_dict=True
    )
    if not stored or stored.purchase_invoice != invoice:
        return []
    texts = (stored.warnings, stored.draft_warnings)
    lines = "\n".join(text for text in texts if text).splitlines()
    note = _("When the draft was made: {0}")
    return [note.format(_unmarked(line)) for line in lines if line.strip()]


def _unmarked(text: str) -> str:
    """Text the intake's fields hold, with `_MARKUP`'s escapes undone, and nothing else."""
    for character, escaped in _MARKUP.items():
        text = text.replace(str(escaped), chr(character))
    return text


def offered(accounts: list[str]) -> list[str]:
    """The accounts offered for adding to the supplier: none to a user who may not create bank
    accounts, who still sees the warning (REQ-003-PRS-F019)."""
    return accounts if frappe.has_permission("Bank Account", "create") else []


def _reason(error: Exception) -> str:
    return error.said(_) if isinstance(error, MappingError) else str(error)


@dataclass
class ReadNotes:
    """What a form shows of what the e-invoice states: warnings, the accounts to offer adding
    to the supplier, its Skonto, and a draft's warning of a Skonto its payment schedule doesn't
    hold."""

    warnings: list[str]
    unknown_accounts: list[str]
    skonto: list[str]
    banks: dict[str, str | None]
    schedule: list[str]


def read_notes(read_values: str, supplier: str | None, draft: Document | None = None) -> ReadNotes:
    """The warnings of an account the supplier doesn't hold and of what is paid already
    (REQ-003-PRS-F019, REQ-003-PRS-F024), the e-invoice's Skonto, and for `draft` the warning
    while its payment schedule doesn't hold it (REQ-003-PRS-F025); or a note that they couldn't
    be worked out, with the reason, so that a form never takes silence for no warning, and
    always opens. As text, which the forms escape."""
    try:
        read = json.loads(read_values)
        needed = (
            "type_code",
            "currency_code",
            "issue_date",
            "seller",
            "payee",
            "payment_instructions",
            "payment_terms",
            "payment_schedule",
            "totals",
        )
        model = purchase_invoice.invoice_of_read({key: read[key] for key in needed if key in read})
        warnings, unknown = payment_notes(model, supplier)
    except Exception as error:  # noqa: BLE001 - the form opens and saves whatever the check meets
        note = _("The e-invoice's warnings couldn't be worked out: {0}")
        return ReadNotes([note.format(_reason(error))], [], [], {}, [])
    # Apart, so that the banks, and the Skonto, leave the payment warnings as they are.
    try:
        bics = purchase_invoice.account_bics(model)
        banks = {account: _bank_of(bics.get(account)) for account in unknown}
    except Exception:  # noqa: BLE001 - the user then chooses the bank, as for one not found
        banks = {}
    try:
        skonto = _skonto_lines(model)
        schedule = _skonto_warning(model, draft) if draft is not None else []
    except Exception as error:  # noqa: BLE001 - the form opens and saves whatever the check meets
        note = _("The e-invoice's Skonto couldn't be worked out: {0}")
        return ReadNotes([*warnings, note.format(_reason(error))], unknown, [], banks, [])
    return ReadNotes(warnings, unknown, skonto, banks, schedule)


def _bank_of(bic: str | None) -> str | None:
    """The one bank whose BIC is `bic`, in 8 characters or in 11 ending in `XXX`
    (REQ-003-PRS-F019)."""
    if not bic:
        return None
    short = bic[:8] if len(bic) == 11 and bic.endswith("XXX") else bic
    written = sorted({short, f"{short}XXX"} if len(short) == 8 else {bic})
    banks = frappe.get_all("Bank", filters={"swift_number": ["in", written]}, pluck="name")
    return banks[0] if len(banks) == 1 else None


def _as_written(value: Decimal) -> str:
    """A number of the e-invoice's payment terms as it states it, with the system's decimal
    separator: neither rounded nor grouped, as its digits aren't bounded."""
    return f"{value:f}".replace(".", get_number_format().decimal_separator or ".")


def _skonto_lines(model: Any) -> list[str]:
    """Each discount for early payment the payment terms state: its percentage, base amount,
    days and last day (REQ-003-PRS-F025)."""
    lines: list[str] = []
    for skonto in purchase_invoice.skontos(model):
        percent, days = _as_written(skonto.percent), skonto.days
        base = None
        if skonto.base_amount is not None:
            base = f"{_as_written(skonto.base_amount)} {model.currency_code or ''}".rstrip()
        last_day = formatdate(skonto.last_day) if skonto.last_day is not None else None
        if base is None and last_day is None:
            line = _("{0} % Skonto within {1} days (BT-20)").format(percent, days)
        elif base is None:
            line = _("{0} % Skonto within {1} days, until {2} (BT-20)").format(
                percent, days, last_day
            )
        elif last_day is None:
            line = _("{0} % Skonto on {2} within {1} days (BT-20)").format(percent, days, base)
        else:
            line = _("{0} % Skonto on {2} within {1} days, until {3} (BT-20)").format(
                percent, days, base, last_day
            )
        lines.append(line)
    return lines


def _skonto_warning(model: Any, draft: Document) -> list[str]:
    """Until the draft is submitted, while it isn't marked as paid and has a payment schedule
    that holds no Skonto the e-invoice grants on the whole amount, the warning naming the
    percentage and last day of the one ending first that isn't past, and where no row is due by
    then, to move a row's due date there (REQ-003-PRS-F025). The app sets no discount itself."""
    skonto = purchase_invoice.skonto_for_schedule(model, today=_today())
    rows = draft.get("payment_schedule") or []
    if skonto is None or skonto.last_day is None or draft.docstatus != 0 or draft.is_paid:
        return []
    if not rows or any(_holds(row, skonto.percent, skonto.last_day) for row in rows):
        return []
    percent, last_day = _as_written(skonto.percent), formatdate(skonto.last_day)
    if not _may_change(draft):
        # The step is for who may take it, whom the draft's box names (REQ-003-PRS-F026).
        note = _("{0} % Skonto until {1} (BT-20): not entered in the payment schedule yet")
        return [note.format(percent, last_day)]
    if any(row.due_date and getdate(row.due_date) >= skonto.last_day for row in rows):
        note = _(
            "{0} % Skonto until {1} (BT-20): enter on a row the discount type Percentage, the "
            "discount {0} and the discount date {1}"
        )
    else:
        note = _(
            "{0} % Skonto until {1} (BT-20): move a row's due date there, then enter the "
            "discount type Percentage, the discount {0} and the discount date {1}"
        )
    return [note.format(percent, last_day)]


def _today() -> date:
    return getdate()


def _holds(row: Any, percent: Decimal, last_day: date) -> bool:
    """Whether a row of the payment schedule holds the Skonto."""
    df = row.meta.get_field("discount")
    stored = from_stored(
        row.discount or 0, get_field_precision(df, doc=row), term="BT-20", field=df.label
    )
    return (
        row.discount_type == "Percentage"
        and stored == percent
        and bool(row.discount_date)
        and getdate(row.discount_date) == last_day
    )


def _findings_note(intake: str) -> list[str]:
    """That the e-invoice has findings, and how many block: `fatal`, `error` and "no verdict"
    (REQ-001, Terms; REQ-003-PRS-F006)."""
    count, blocking = _counted(intake)
    if not count:
        return []
    if count == 1:
        note = _("The e-invoice has 1 finding ({1} blocking): intake {2}")
    else:
        note = _("The e-invoice has {0} findings ({1} blocking): intake {2}")
    return [note.format(count, blocking, intake)]


def _counted(intake: str) -> tuple[int, int]:
    """How many findings the intake has, and how many of them block, those its lists don't show
    included (REQ-003-PRS-F006)."""
    rows = frappe.get_all(
        "E-Invoice Intake Finding",
        filters={"parenttype": DOCTYPE, "parent": intake},
        fields=["flag", "further", "further_blocking"],
    )
    count = sum(row.further or 1 for row in rows)
    blocking = sum(row.further_blocking if row.further else row.flag in _BLOCKING for row in rows)
    return count, blocking


def payment_notes(model: Any, supplier: str | None) -> tuple[list[str], list[str]]:
    """The warnings of each account the e-invoice asks to be paid to that none of the supplier's
    bank accounts that aren't disabled holds, naming another payee (REQ-003-PRS-F019), and of
    what is paid or collected already (REQ-003-PRS-F024); and those accounts, for the forms to
    offer adding them to the supplier."""
    notes: list[str] = []
    unknown: list[str] = []
    if supplier:
        known = recognition.held_accounts(supplier).get(supplier, set())
        for account, payee in purchase_invoice.unknown_accounts(model, known):
            unknown.append(account)
            if payee:
                note = _(
                    "The e-invoice asks for payment to {0}, for {1}, an account the supplier "
                    "doesn't have"
                ).format(account, payee)
            else:
                note = _(
                    "The e-invoice asks for payment to {0}, an account the supplier doesn't have"
                ).format(account)
            notes.append(note)
    paid, means = purchase_invoice.paid_already(model)
    if paid is not None:
        note = _("{0} was paid already (BT-113): ERPNext shows the grand total as outstanding")
        notes.append(note.format(fmt_money(paid, currency=model.currency_code)))
    if means and purchase_invoice.is_cash(means):
        note = _(
            "Its payment means is {0} (BT-81): check whether it was paid already; don't pay it by "
            "transfer"
        )
        notes.append(note.format(codes.named(codes.PAYMENT_MEANS, means)))
    elif means:
        note = _(
            "The supplier collects it by its payment means {0} (BT-81); don't pay it by transfer"
        )
        notes.append(note.format(codes.named(codes.PAYMENT_MEANS, means)))
    return notes, unknown


def _intake_of(invoice: Document) -> tuple[str, str] | None:
    """The intake, and what it read, of the draft or of the invoice it was amended from."""
    name: str | None = invoice.name
    for _step in range(20):
        if not name:
            return None
        found = frappe.db.get_value(
            DOCTYPE, {"purchase_invoice": name}, ["name", "read_values"], as_dict=True
        )
        if found and found.read_values:
            return found.name, found.read_values
        name = (
            invoice.amended_from
            if name == invoice.name
            else frappe.db.get_value(PURCHASE_INVOICE, name, "amended_from")
        )
    return None


# The totals whose difference is one of VAT (REQ-003-PRS-F020).
_VAT_TERMS = ("BT-110", "BT-111", "BT-112")


def _total_differences(
    invoice: Document, read_values: str, *, terms: tuple[str, ...] | None = None
) -> list[tuple[str, str]]:
    """Each total of the draft that differs from the e-invoice's, as its field and the text of
    both values, of the `terms` where given (REQ-003-PRS-F021)."""
    read = json.loads(read_values)
    # Only what the check needs, rather than the whole e-invoice, on each load and save.
    needed = {key: read[key] for key in ("type_code", "tax_currency_code", "totals") if key in read}
    model = purchase_invoice.invoice_of_read(needed)
    company_currency = frappe.get_cached_value("Company", invoice.company, "default_currency")
    meta = frappe.get_meta(PURCHASE_INVOICE)
    differences = []
    for total in purchase_invoice.checked_totals(model, company_currency):
        if terms is not None and total.term not in terms:
            continue
        df = meta.get_field(total.field)
        computed = from_stored(
            invoice.get(total.field) or 0,
            get_field_precision(df, doc=invoice),
            term=total.term,
            field=df.label,
        )
        if computed != total.stated:
            currency = company_currency if total.field.startswith("base_") else invoice.currency
            text = _("ERPNext {0}, the e-invoice ({1}) {2}").format(
                fmt_money(computed, currency=currency),
                total.term,
                fmt_money(total.as_written, currency=currency),
            )
            differences.append((total.field, text))
    return differences


def refuse_deletion(doc: Document) -> None:
    """No intake is deleted while its purchase invoice exists, nor once it was closed holding an
    e-invoice it read, also after it is read again, as a rejected invoice stays on record
    (REQ-003-PRS-NF001)."""
    if doc.purchase_invoice and frappe.db.exists(PURCHASE_INVOICE, doc.purchase_invoice):
        frappe.throw(
            _("The intake can't be deleted while its purchase invoice {0} exists.").format(
                escape_html(doc.purchase_invoice)
            )
        )
    if doc.closed_with_e_invoice:
        frappe.throw(
            _("A closed intake that holds an e-invoice stays on record, as a rejected invoice.")
        )


def refuse_draft_rename(
    invoice: Document,
    method: str | None = None,
    old: str | None = None,
    new: str | None = None,
    merge: bool = False,
) -> None:
    """Frappe's `before_rename` of a Purchase Invoice: one made from an intake, or amended from
    one, and one an intake names as earlier keep their names, which the intakes name; nor is
    another merged into one made from an intake, which would move its links there
    (REQ-003-PRS-NF002)."""
    if _intake_of(invoice) is not None:
        frappe.throw(_("A purchase invoice made from an intake keeps its name."))
    if frappe.db.exists(DOCTYPE, {"earlier_doctype": PURCHASE_INVOICE, "earlier": invoice.name}):
        frappe.throw(_("A purchase invoice an intake names keeps its name."))
    merged_into = merge and new and frappe.db.exists(PURCHASE_INVOICE, new)
    into = frappe.get_doc(PURCHASE_INVOICE, new) if merged_into else None
    if into is not None and _intake_of(into) is not None:
        frappe.throw(_("No purchase invoice is merged into one made from an intake."))


def refuse_file_rename(file: Document, method: str | None = None, *args: object) -> None:
    """Frappe's `before_rename` of a File: a file the rows of an intake or a kept e-invoice name
    keeps its name, which they name (REQ-003-PRS-NF002, REQ-001-PRS-F006)."""
    if _held_by(file.name, moving=True):
        frappe.throw(_("The file of an intake or of a kept e-invoice keeps its name."))


def draft_html(doc: Document) -> str:
    """The intake's purchase invoice draft, as a link; kept as text, so that it doesn't stop
    the draft's deletion (REQ-003-PRS-F001)."""
    if not doc.purchase_invoice:
        return ""
    href = f"/app/purchase-invoice/{quote(doc.purchase_invoice)}"
    label = escape_html(doc.purchase_invoice)
    return f'<p>{escape_html(_("Purchase invoice"))}: <a href="{escape_html(href)}">{label}</a></p>'


def earlier_html(doc: Document) -> str:
    """The earlier intake or purchase invoice the intake names, as a link (REQ-003-PRS-F013,
    REQ-003-PRS-F014); kept as text, so that it doesn't stop that record's deletion."""
    if not doc.earlier or not doc.earlier_doctype:
        return ""
    href = f"/app/{frappe.scrub(doc.earlier_doctype).replace('_', '-')}/{quote(doc.earlier)}"
    label = escape_html(f"{_(doc.earlier_doctype)} {doc.earlier}")
    return f'<p>{escape_html(_("Earlier"))}: <a href="{escape_html(href)}">{label}</a></p>'


def read_values_html(doc: Document) -> str:
    """What was read, as HTML whose every value is escaped: each group of terms a list of its
    terms by plain names, each repeated group numbered, each code of a code list the app brings
    with its name there, and each date as the site shows dates (REQ-003-PRS-F001)."""
    if not doc.read_values:
        return ""
    # Each code named once, however many lines show it.
    names: dict[tuple[str, str], str] = {}
    return _html(json.loads(doc.read_values), None, names)


# The plain names of the model's terms whose own name isn't one, by the model's name.
# Words written in capitals.
_CAPITALS = {"vat": "VAT", "id": "ID"}
# The code list of each term whose code is named, by the model's name.
_CODE_LISTS = {
    "means_code": codes.PAYMENT_MEANS,
    "category_code": codes.VAT_CATEGORIES,
    "vat_category_code": codes.VAT_CATEGORIES,
    "unit_code": codes.UNITS,
    "base_quantity_unit_code": codes.UNITS,
    "basis_period_unit": codes.UNITS,
    "exemption_reason_code": codes.EXEMPTION_REASONS,
}
# The terms holding a country code, named by ERPNext's countries.
_COUNTRIES = ("country_code", "item_country_of_origin")
_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
# The entries of a repeated group shown, of which a crafted e-invoice can hold hundreds of
# thousands (REQ-003-PRS-F001).
_LISTED = 500


def _html(value: object, key: str | None, names: dict[tuple[str, str], str]) -> str:
    if isinstance(value, dict):
        items = "".join(
            f"<dt>{escape_html(_label(name))}</dt><dd>{_html(item, name, names)}</dd>"
            for name, item in value.items()
        )
        return f"<dl>{items}</dl>"
    if isinstance(value, list):
        items = "".join(f"<li>{_html(item, key, names)}</li>" for item in value[:_LISTED])
        further = len(value) - _LISTED
        more = f"<p>{escape_html(_('{0} further').format(further))}</p>" if further > 0 else ""
        return f"<ol>{items}</ol>{more}"
    return escape_html(_shown_value(key, str(value), names))


def _label(name: str) -> str:
    if name in read_labels.LABELS:
        return _(read_labels.LABELS[name], context=read_labels.CONTEXT)
    words = [_CAPITALS.get(word, word) for word in name.split("_")]
    label = " ".join([words[0][:1].upper() + words[0][1:], *words[1:]])
    return _(label)


def _shown_value(key: str | None, value: str, names: dict[tuple[str, str], str]) -> str:
    """A code with its name, each looked up once in `names`; a date as the site shows dates, and
    as it came where it is none."""
    if key in _CODE_LISTS:
        uri = _CODE_LISTS[key]
        if (uri, value) not in names:
            names[uri, value] = codes.named(uri, value)
        return names[uri, value]
    if key in _COUNTRIES:
        if ("Country", value) not in names:
            country = codes.country_name(value)
            names["Country", value] = f"{value} ({_(country)})" if country else value
        return names["Country", value]
    if key and (key.endswith("date") or key in ("start", "end")) and _ISO_DATE.fullmatch(value):
        try:
            # A date object: Frappe takes the string of some dates, as 0001-01-01, for none.
            return formatdate(date.fromisoformat(value))
        except ValueError:
            return value
    return value


# The reviewer's tick on a purchase invoice made from an intake, and who set it when
# (REQ-003-PRS-F022).
CHECKED = "haflinger_findings_checked"
CHECKED_BY = "haflinger_findings_checked_by"
CHECKED_ON = "haflinger_findings_checked_on"


def record_findings_checked(invoice: Document, method: str | None = None) -> None:
    """Frappe's `validate` of a Purchase Invoice: who ticked "Findings checked" and when, which
    the app alone records, kept while the tick stays (REQ-003-PRS-F022). A new invoice, an
    amendment too, starts without the tick it was copied with, as the form's Amend copies it."""
    if invoice.is_new() and invoice.get(CHECKED_ON):
        invoice.set(CHECKED, 0)
    if not invoice.get(CHECKED):
        invoice.set(CHECKED_BY, None)
        invoice.set(CHECKED_ON, None)
        return
    before = None if invoice.is_new() else invoice.get_doc_before_save()
    if before is not None and before.get(CHECKED) and before.get(CHECKED_ON):
        invoice.set(CHECKED_BY, before.get(CHECKED_BY))
        invoice.set(CHECKED_ON, before.get(CHECKED_ON))
    else:
        invoice.set(CHECKED_BY, frappe.session.user)
        invoice.set(CHECKED_ON, now_datetime())


def before_draft_submit(invoice: Document, method: str | None = None) -> None:
    """Frappe's `before_submit` of a Purchase Invoice made from an intake, or amended from one:
    refused while the e-invoice has a blocking finding and no one ticked "Findings checked"
    (REQ-003-PRS-F022), and while its kept e-invoice isn't attached as it was kept
    (REQ-003-PRS-F023), with every reason."""
    found = _intake_of(invoice)
    if found is None:
        return
    name = found[0]
    problems: list[str] = []
    blocking = _counted(name)[1]
    if blocking and not invoice.get(CHECKED):
        if blocking == 1:
            note = _(
                "The e-invoice has 1 blocking finding: check it on {1}, then tick {2} on the {3} "
                "tab"
            )
        else:
            note = _(
                "The e-invoice has {0} blocking findings: check them on {1}, then tick {2} on the "
                "{3} tab"
            )
        problems.append(note.format(blocking, name, _("Findings checked"), _("E-Invoice")))
    problems += kept.unchanged(invoice)
    if problems:
        frappe.throw("<br>".join(problems), title=_("Not submitted"))


def keep_for_amendment(invoice: Document, method: str | None = None) -> None:
    """Frappe's `on_update` of a Purchase Invoice: the amendment of one made from an intake
    keeps the intake's e-invoice anew (REQ-001-PRS-F005, REQ-003-PRS-F023), after
    `kept.drop_copies` dropped the copies Frappe made of the one amended."""
    if not (invoice.flags.in_insert and invoice.get("amended_from")) or invoice.get(kept.TABLE):
        return
    found = _intake_of(invoice)
    if found is None:
        return
    doc = frappe.get_doc(DOCTYPE, found[0])
    # Where the intake's e-invoice is gone, the amendment is made without, and its submit is
    # refused, saying so.
    for row in doc.files:
        if _is_e_invoice(row) and row.file:
            attached = {
                "name": row.file,
                "attached_to_doctype": DOCTYPE,
                "attached_to_name": doc.name,
            }
            if not frappe.db.exists("File", attached):
                return
            # Read as `_keep_e_invoices` reads it: its bytes may be gone from disk or unreadable,
            # or the file no longer one of the intake's own private files.
            try:
                _own_file(doc, row.file).get_content(encodings=())
            except OSError, frappe.ValidationError:
                frappe.clear_last_message()
                return
    _keep_e_invoices(doc, invoice)


def learn_part_numbers(invoice: Document, method: str | None = None) -> None:
    """Frappe's `on_submit` of a Purchase Invoice made from an intake: the supplier's part
    number each line with an item keeps, recorded on the item for the supplier, where it has
    none for it yet, no other item has that number for the supplier and the user may edit it,
    with a comment naming the invoice (REQ-003-PRS-F018). One that can't be recorded is logged,
    and the submit goes on."""
    if not invoice.supplier or _intake_of(invoice) is None:
        return
    items: set[str] = set()
    part_nos: set[str] = set()
    for line in invoice.items:
        part_no = line.get("haflinger_supplier_part_no")
        if not (line.item_code and part_no) or line.item_code in items or part_no in part_nos:
            continue
        items.add(line.item_code)
        part_nos.add(part_no)
        # Another item that counts with it for the supplier keeps it alone, so that it still
        # recognizes one (REQ-003-PRS-F017).
        # Received or escaped, whichever the line holds, as `_item` matches it, and exactly: the
        # database compares without regard to case (REQ-003-PRS-NF004).
        held = {part_no, part_no.replace("&lt;", "<"), purchase_invoice.no_tags(part_no)}
        rows = frappe.get_all(
            "Item Supplier",
            filters={
                "parenttype": "Item",
                "supplier": invoice.supplier,
                "supplier_part_no": ["in", sorted(held)],
            },
            fields=["parent", "supplier_part_no"],
        )
        holders = [row.parent for row in rows if row.supplier_part_no in held]
        if set(_counting(holders)) - {line.item_code}:
            continue
        item = frappe.get_doc("Item", line.item_code)
        rows = [row for row in item.supplier_items if row.supplier == invoice.supplier]
        if any(row.supplier_part_no for row in rows):
            continue
        if not frappe.has_permission("Item", "write", doc=item):
            continue
        frappe.db.savepoint("haflinger_part_no")
        shown = len(frappe.local.message_log)
        try:
            if rows:
                rows[0].supplier_part_no = part_no
            else:
                item.append(
                    "supplier_items", {"supplier": invoice.supplier, "supplier_part_no": part_no}
                )
            item.save()
            note = _("Supplier part number {0} of {1} recorded from {2}")
            item.add_comment(
                "Comment", escape_html(note.format(part_no, invoice.supplier, invoice.name))
            )
        except Exception:  # noqa: BLE001 - the submit goes on without the number
            # To the savepoint alone: a full rollback would undo the submit.
            frappe.db.rollback(save_point="haflinger_part_no")
            # The submit completes: the refusal's message isn't shown with it.
            del frappe.local.message_log[shown:]
            frappe.log_error(
                title=_("Supplier part number for {0} not recorded").format(line.item_code),
                reference_doctype=PURCHASE_INVOICE,
                reference_name=invoice.name,
            )


def amends_the_same(invoice: Document, method: str | None = None) -> None:
    """Frappe's `validate` of a Purchase Invoice: one made to amend another, as it is inserted
    or by a later change, only where its user may read that one; one amending an invoice that
    leads to an intake only in that invoice's company (REQ-003-PRS-F023); which invoice a saved
    one amends stays, where that leads to an intake, as its checks at submit find the intake
    through it (REQ-003-PRS-NF002)."""
    amended = invoice.get("amended_from")
    before = None if invoice.is_new() else invoice.get_doc_before_save()
    changed = before is None or before.get("amended_from") != amended
    if changed and before is not None and _intake_of(before) is not None:
        label = _(invoice.meta.get_label("amended_from"))
        frappe.throw(_("The app alone records the {0} of {1}").format(label, invoice.name))
    # Frappe refuses an invoice that doesn't exist as the link's value.
    if not amended or not frappe.db.exists(PURCHASE_INVOICE, amended):
        return
    note = _("This purchase invoice amends {0}, of another company or one you may not read")
    # Every amendment, so that the refusal doesn't tell which invoices came from an intake.
    if changed and not frappe.has_permission(PURCHASE_INVOICE, "read", doc=amended):
        frappe.throw(note.format(amended))
    company = frappe.db.get_value(PURCHASE_INVOICE, amended, "company")
    if company != invoice.company and _intake_of(invoice) is not None:
        frappe.throw(note.format(amended))
