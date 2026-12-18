"""The job that reads an intake's files: its time, the mark of an intake being read, what it
stores, the findings, known numbers, and the drafts it makes at once (REQ-003-PRS-F005).
"""

import hashlib
import json
import time
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime
from rq.timeouts import BaseTimeoutException

from haflinger_saddle import reading, recognition
from haflinger_saddle.intake.common import (
    _EMAIL,
    _TEXT,
    DOCTYPE,
    _cut,
    _insert,
    _remove,
    _roll_back,
    _save,
    _shown,
    _text,
)
from haflinger_saddle.intake.draft import make_draft
from haflinger_saddle.intake.files import _HELD_FILES, _clear, _delete, _keep, _own_file
from haflinger_saddle.intake.reasons import (
    DRAFT_STOPPED,
    E_INVOICE,
    NO_DRAFT_YET,
    READING_STOPPED,
    TIME_UP,
    _reading_said,
    _said,
    _wait_for_draft,
    _written,
    waiting_reason,
)
from haflinger_saddle.mapping import purchase_invoice

# The time for the job that reads an intake's files, in seconds (REQ-003-PRS-F005).
JOB_TIME_LIMIT = 360
# RQ's timeout for the reading's job: its own time, and a minute beyond, as the job ends itself
# within its time.
_JOB_TIMEOUT = JOB_TIME_LIMIT + 60
# The minute and a half after which RQ's worker ends a job past its timeout at the latest.
_WORKER_GRACE = 90
# How long after its mark a reading counts as stopped (REQ-003-PRS-F002): beyond the job's RQ
# timeout, its worker's grace and as long again to spare. With Frappe's scheduler looking every
# 4 minutes, an intake whose reading stopped is found within 15 minutes of the start.
STOPPED_AFTER = _JOB_TIMEOUT + 2 * _WORKER_GRACE
# How long an intake stays Received without its reading starting before it is queued again, and
# as long again before it fails (REQ-003-PRS-F002).
_NOT_STARTED_AFTER = 10 * 60
# A file read as an e-invoice: its row, what was read, whether it is an XML file or a PDF, and the
# SHA-256 of its content.
type _Found = tuple[Document, reading.Read, reading.Kind, str]
# The statuses of an intake whose e-invoice file, or invoice number, a later one may repeat
# (REQ-003-PRS-F013, REQ-003-PRS-F014).
_ACTIVE = ("Draft made", "Waiting")
_FINDINGS = 500
# Flags, the most severe first; the row counting the findings not listed takes the first.
_SEVERITY = ("fatal", "error", "no verdict", "warning", "information")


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


# The flags of a blocking finding (REQ-001, Terms), and "no verdict" (REQ-003-PRS-F006).
_BLOCKING = ("fatal", "error", "no verdict")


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
