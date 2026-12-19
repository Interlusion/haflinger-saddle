"""How an intake is received: an upload, an e-mail's attachments, and the scheduler's check for
readings that stopped or never started (REQ-003-PRS-F002, REQ-003-PRS-F003,
REQ-003-PRS-F004).
"""

from collections.abc import Callable, Iterable
from datetime import timedelta

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime
from frappe.utils.background_jobs import is_job_enqueued

from haflinger_saddle import intake_permissions
from haflinger_saddle.database import ends_the_transaction
from haflinger_saddle.intake.common import DOCTYPE, _insert, _remove, _roll_back, _save, _text
from haflinger_saddle.intake.files import _add_file
from haflinger_saddle.intake.job import (
    _NOT_STARTED_AFTER,
    STOPPED_AFTER,
    _fail_stopped,
    _queue,
    _read_job,
    _stopped,
)
from haflinger_saddle.intake.reasons import NOT_STARTED, QUEUED_AGAIN, READING_STOPPED, _written

# The time for the job that takes an e-mail's attachments onto its intake, in seconds.
_TAKE_TIME_LIMIT = 300
# The attachments of one e-mail taken (REQ-003-PRS-F004).
_ATTACHMENTS = 50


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


def _email_of(doc: Document) -> str | None:
    """The e-mail of the intake: the one it took, else the last one received for it."""
    return doc.communication or frappe.db.get_value(
        "Communication",
        {"reference_doctype": DOCTYPE, "reference_name": doc.name, "sent_or_received": "Received"},
        "name",
        order_by="creation desc",
    )


def _being_taken(doc: Document) -> bool:
    """Whether the taking of the e-mail the intake takes when read again waits or runs
    (REQ-003-PRS-F004)."""
    email = _email_to_take(doc)
    return bool(email and is_job_enqueued(_take_job(email)))


def _email_to_take(doc: Document) -> str | None:
    """The e-mail whose attachments an intake without files takes when it is read again, as one
    whose take failed or never ran; the refusals wait for that taking (REQ-003-PRS-F004)."""
    return None if doc.files else _email_of(doc)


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
