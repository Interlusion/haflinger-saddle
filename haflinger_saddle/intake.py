"""The intake of received e-invoices (REQ-003).

An uploaded file becomes an intake (REQ-003-PRS-F003), whose files a background job reads
(REQ-003-PRS-F005): each XML file or PDF of up to 20 MB (REQ-003-PRS-F007) through Haflinger,
in a child process, within 2 minutes, its official rules and, for a seller in Germany
(REQ-001-PRS-F009), the German VAT check within 45 seconds each (REQ-003-PRS-F008, ADR-004),
the job within 6 minutes. The intake then shows its status and reason, what became of each
file, what was read and the findings in three lists (REQ-003-PRS-F001, REQ-003-PRS-F006). An
e-invoice read waits, "no draft made yet", until drafts are made.

The operator can close an intake, and read it again, unless it has a draft or is being read
(REQ-003-PRS-F002). The job marks an intake as being read, committed, before it reads; a mark
left behind, as by a worker the system ended, is found by Frappe's scheduler, and the intake gets
Failed, "reading stopped".

What a received file says is shown as text: each value from it has its markup escaped, and is
cut, before it is stored in a field the desk shows; what was read is shown as escaped HTML.
"""

import json
import time
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import escape_html, now_datetime

from haflinger_saddle import reading

DOCTYPE = "E-Invoice Intake"
# The time for the job that reads an intake's files, in seconds (REQ-003-PRS-F005).
JOB_TIME_LIMIT = 360
# The reason an e-invoice read waits for, until drafts are made.
NO_DRAFT_YET = "no draft made yet"
E_INVOICE = "E-invoice"
READING_STOPPED = "reading stopped"
# How long after its mark a reading counts as stopped (REQ-003-PRS-F002): 10 minutes, beyond the
# job's time, the minute RQ gives it beyond that, and the minute and a half after which RQ's
# worker ends a job past its time at the latest; with Frappe's scheduler looking every 4 minutes,
# an intake whose reading stopped is found within 15 minutes of the start.
_QUEUE_SPARE = 60
STOPPED_AFTER = 600
# The longest seller name, invoice number and file name the intake's own fields show, and the
# longest other text from a received file or about it, as a reason or a finding's text; what was
# read keeps them whole. Escaped, such a text stays within its column's 64 KB.
_SHOWN = 140
_TEXT = 8000
# What makes a text markup, escaped; `&` is left as it is, so that a search for a name such as
# "Example GmbH & Co. KG" finds it, and an entity it starts is shown as text all the same.
_MARKUP = str.maketrans({"<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})


@frappe.whitelist(methods=["POST"])
def upload() -> str:
    """The intake of the file uploaded through Frappe's `upload_file` with this method, which
    keeps it as a private file and queues its reading (REQ-003-PRS-F003)."""
    frappe.has_permission(DOCTYPE, "create", throw=True)
    content = getattr(frappe.local, "uploaded_file", None)
    file_name = getattr(frappe.local, "uploaded_filename", None)
    if content is None or not file_name:
        frappe.throw(_("No file was uploaded."))
    return create([(file_name, content)]).name


def create(files: Iterable[tuple[str, bytes]]) -> Document:
    """A new intake of the files, each kept as a private file, Received, with its reading queued
    for once the transaction is committed (REQ-003-PRS-F005)."""
    doc = frappe.get_doc({"doctype": DOCTYPE, "status": "Received"}).insert()
    for file_name, content in files:
        file = frappe.get_doc(
            {
                "doctype": "File",
                "file_name": file_name,
                "attached_to_doctype": DOCTYPE,
                "attached_to_name": doc.name,
                "is_private": 1,
                "content": content,
            }
        ).insert(ignore_permissions=True)
        doc.append("files", {"file": file.name, "file_name": _shown(file.file_name)})
    doc.save()
    _queue(doc.name)
    return doc


@frappe.whitelist(methods=["POST"])
def close(intake: str) -> None:
    """The intake Closed by the operator, unless it has a draft or is being read
    (REQ-003-PRS-F002)."""
    doc = _changeable(intake)
    if doc.status == "Closed":
        frappe.throw(_("The intake is closed already."))
    doc.status, doc.reason = "Closed", _("closed by {0}").format(frappe.session.user)
    doc.save()


@frappe.whitelist(methods=["POST"])
def read_again(intake: str) -> None:
    """The intake Received again, without what was read and found, and its reading queued, unless
    it has a draft or is being read (REQ-003-PRS-F002)."""
    doc = _changeable(intake)
    _clear(doc)
    doc.status, doc.reason, doc.reading_started = "Received", None, None
    for row in doc.files:
        row.result = None
    doc.save()
    _queue(doc.name)


def _changeable(intake: str) -> Document:
    doc = frappe.get_doc(DOCTYPE, intake)
    doc.check_permission("write")
    if doc.status == "Draft made":
        frappe.throw(_("The intake has a draft; it is closed with its purchase invoice."))
    if being_read(doc.status, doc.reading_started):
        frappe.throw(_("The intake is being read; wait until the reading ends."))
    return doc


def being_read(status: str, started: datetime | None) -> bool:
    """Whether an intake is being read: marked, and not as long ago as a reading counts as
    stopped, whether or not the scheduler found it (REQ-003-PRS-F002)."""
    return status == "Received" and started is not None and not _stopped(started)


def _stopped(started: datetime | None) -> bool:
    return started is not None and started < now_datetime() - timedelta(seconds=STOPPED_AFTER)


def _queue(intake: str) -> None:
    frappe.enqueue(
        read,
        queue="long",
        timeout=JOB_TIME_LIMIT + _QUEUE_SPARE,
        enqueue_after_commit=True,
        intake=intake,
    )


def find_stopped() -> None:
    """Frappe's scheduler: each intake whose reading was marked more than `STOPPED_AFTER` ago and
    neither ended nor failed gets Failed, "reading stopped" (REQ-003-PRS-F002)."""
    since = now_datetime() - timedelta(seconds=STOPPED_AFTER)
    for name in frappe.get_all(
        DOCTYPE,
        filters={"status": "Received", "reading_started": ["<", since]},
        pluck="name",
    ):
        # Again, locked: a job may have ended the reading since.
        found = frappe.db.get_value(
            DOCTYPE, name, ["status", "reading_started"], as_dict=True, for_update=True
        )
        if found and found.status == "Received" and _stopped(found.reading_started):
            _fail_stopped(name)


def read(intake: str) -> None:
    """The background job: the intake's files read, and what was read and found stored on it,
    replacing what was there. An intake that isn't Received, or is being read already, is left
    as it is; else it is marked as being read, committed, until the job ends. An error the job
    doesn't expect gives Failed, "reading stopped", logged in Frappe's error log, rather than an
    intake left Received."""
    if not _start(intake):
        return
    frappe.db.savepoint("haflinger_intake_read")
    try:
        _read(frappe.get_doc(DOCTYPE, intake))
    except Exception:  # noqa: BLE001 - no intake is left Received (REQ-003-URS-F002)
        try:
            frappe.db.rollback(save_point="haflinger_intake_read")
        except Exception:  # noqa: BLE001 - the database ended the transaction, the savepoint too
            frappe.db.rollback()
        frappe.log_error(title=_("Reading the e-invoice intake {0} stopped").format(intake))
        _fail_stopped(intake)


def _fail_stopped(intake: str) -> None:
    """The intake Failed, "reading stopped", and so each file it has no result for."""
    frappe.db.set_value(
        DOCTYPE,
        intake,
        {"status": "Failed", "reason": READING_STOPPED, "reading_started": None},
    )
    frappe.db.set_value(
        "E-Invoice Intake File",
        {"parenttype": DOCTYPE, "parent": intake, "result": ["is", "not set"]},
        "result",
        _("not read: {0}").format(READING_STOPPED),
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


def _read(doc: Document) -> None:
    job_deadline = time.monotonic() + JOB_TIME_LIMIT
    found: reading.Read | None = None
    failure: str | None = None
    no_e_invoice: list[str] = []
    for row in doc.files:
        content = frappe.get_doc("File", row.file).get_content(encodings=())
        now = time.monotonic()
        if reading.kind(content) is None:
            row.result = _("not read: neither an XML file nor a PDF")
            continue
        if len(content) > reading.MAX_SIZE:
            row.result = _("not read: too large")
            failure = failure or "too large"
            continue
        if now >= job_deadline:
            row.result = _("not read in time")
            failure = failure or "time limit"
            continue
        timeout = min(job_deadline - now, reading.FILE_TIME_LIMIT)
        try:
            read_file = reading.read_file(content, timeout=timeout)
        except reading.Refused as error:
            row.result = _("refused: {0}").format(_text(error))
            failure = failure or f"{row.file_name}: {_text(error)}"
        except reading.NotAnEInvoice as error:
            row.result = _("no e-invoice: {0}").format(_text(error))
            no_e_invoice.append(f"{row.file_name}: {_text(error)}")
        except reading.OutOfTime:
            row.result = _("not read: time limit")
            failure = failure or "time limit"
        except reading.Stopped as error:
            frappe.log_error(
                title=_("Reading {0} of {1} stopped").format(row.file_name, doc.name),
                message=str(error),
            )
            row.result = _("not read: {0}").format(READING_STOPPED)
            failure = failure or READING_STOPPED
        else:
            row.result = E_INVOICE
            found = found or read_file
    _clear(doc)
    if found is not None:
        _store(doc, found)
        doc.status, doc.reason = "Waiting", NO_DRAFT_YET
    elif failure is not None:
        doc.status, doc.reason = "Failed", _cut(failure, _TEXT)
    else:
        doc.status = "Not an e-invoice"
        doc.reason = _cut("; ".join(no_e_invoice), _TEXT) or _("no XML file and no PDF")
    doc.reading_started = None
    doc.save(ignore_permissions=True)


def _clear(doc: Document) -> None:
    doc.seller_name = doc.invoice_number = doc.invoice_date = doc.read_values = None
    doc.set("findings", [])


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


def _store(doc: Document, read_file: reading.Read) -> None:
    """What was read, and its findings (REQ-003-PRS-F001, REQ-003-PRS-F006)."""
    values = read_file.values
    doc.seller_name = _shown(values.get("seller", {}).get("name"))
    doc.invoice_number = _shown(values.get("number"))
    doc.invoice_date = values.get("issue_date")
    doc.read_values = json.dumps(values, ensure_ascii=False)
    for finding in read_file.findings:
        doc.append("findings", _finding(finding))


def _finding(finding: dict[str, Any]) -> dict[str, object]:
    text = finding.get("text")
    if finding.get("flag") == "no verdict":
        text = _("No verdict: {0}").format(text)
    return {
        "list": finding.get("list"),
        "flag": _shown(finding.get("flag")),
        "rule": _shown(finding.get("rule")),
        "text": _text(text or ""),
        "terms": _text(", ".join(finding.get("terms") or ())),
        "location": _text(finding.get("location") or ""),
    }


def read_values_html(doc: Document) -> str:
    """What was read, as HTML whose every value is escaped: each group of terms a list of its
    terms by the model's names, each repeated group numbered (REQ-003-PRS-F001)."""
    if not doc.read_values:
        return ""
    return _html(json.loads(doc.read_values))


def _html(value: object) -> str:
    if isinstance(value, dict):
        items = "".join(
            f"<dt>{escape_html(_label(key))}</dt><dd>{_html(item)}</dd>"
            for key, item in value.items()
        )
        return f"<dl>{items}</dl>"
    if isinstance(value, list):
        return "<ol>" + "".join(f"<li>{_html(item)}</li>" for item in value) + "</ol>"
    return escape_html(str(value))


def _label(name: str) -> str:
    return name.replace("_", " ").capitalize()
