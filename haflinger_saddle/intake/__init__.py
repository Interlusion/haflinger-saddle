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
(REQ-003-PRS-F010, REQ-003-PRS-F011, REQ-003-PRS-F012). The reason an e-invoice read waits for
is what is still missing.

Where nothing is missing, reading makes the purchase invoice draft at once; else the operator
makes it, once the reason is resolved, also for a known invoice number or another type code. The
draft holds the mapping's values (`haflinger_saddle.mapping.purchase_invoice`, ADR-005), with
the units, account and kept e-invoice files only ERPNext and the intake know; where ERPNext
refuses it, the intake waits with ERPNext's message and no draft remains (REQ-003-PRS-F015,
REQ-003-PRS-F016). A draft deleted returns its intake to Waiting, and an intake isn't deleted
while its purchase invoice exists (REQ-003-PRS-F002, REQ-003-PRS-NF001).
"""

# What hooks.py, the doctype, the patches and the desk reach by their dotted path
# haflinger_saddle.intake.<name>, and the jobs queued before the package's modules.
from haflinger_saddle.intake.actions import (
    close,
    close_several,
    create_draft,
    create_supplier,
    draft_html,
    earlier_html,
    next_step,
    offers,
    offers_for_supplier,
    read_again,
    read_values_html,
    record_tax_id,
    tax_id_offer,
    validate,
)
from haflinger_saddle.intake.common import DOCTYPE, last_invoice
from haflinger_saddle.intake.files import (
    download,
    files_html,
    give_own_file,
    own_file,
    refuse_file_deletion,
    refuse_file_moving,
    refuse_file_rename,
)
from haflinger_saddle.intake.guards import refuse_deletion, refuse_draft_rename, what_was_received
from haflinger_saddle.intake.invoice_hooks import (
    amends_the_same,
    before_draft_submit,
    draft_deleted,
    draft_onload,
    keep_for_amendment,
    learn_part_numbers,
    mark_booked,
    offered,
    read_notes,
    record_findings_checked,
)
from haflinger_saddle.intake.job import being_read, read
from haflinger_saddle.intake.receiving import find_stopped, receive, received_email, upload

__all__ = [
    "DOCTYPE",
    "amends_the_same",
    "before_draft_submit",
    "being_read",
    "close",
    "close_several",
    "create_draft",
    "create_supplier",
    "download",
    "draft_deleted",
    "draft_html",
    "draft_onload",
    "earlier_html",
    "files_html",
    "find_stopped",
    "give_own_file",
    "keep_for_amendment",
    "last_invoice",
    "learn_part_numbers",
    "mark_booked",
    "next_step",
    "offered",
    "offers",
    "offers_for_supplier",
    "own_file",
    "read",
    "read_again",
    "read_notes",
    "read_values_html",
    "receive",
    "received_email",
    "record_findings_checked",
    "record_tax_id",
    "refuse_deletion",
    "refuse_draft_rename",
    "refuse_file_deletion",
    "refuse_file_moving",
    "refuse_file_rename",
    "tax_id_offer",
    "upload",
    "validate",
    "what_was_received",
]
