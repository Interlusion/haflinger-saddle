"""The intake of received e-invoices (REQ-003): its modules, by the steps of an intake.

- `receiving`: the upload and the e-mail, and the scheduler's check for stopped readings
- `job`: the reading in the background, what it stores and finds, and the drafts made at once
- `files`: the files received and those an e-invoice holds, their protection and download
- `actions`: the operator's steps, what the form offers and says to do next, and its HTML
- `draft`: the purchase invoice draft made from an e-invoice, its items found
- `invoice_hooks`: the draft from then on, as it is shown, submitted, amended or deleted
- `guards`: what only the app may change or delete
- `reasons`: the reasons an intake waits for, and other stored texts the app reads back
- `common`: what these share

Beside the package: `reading` and `reading_child` read a file through Haflinger, `recognition`
finds the company and the supplier, `mapping.purchase_invoice` maps the e-invoice to the draft's
values, and `intake_permissions` says who sees an intake.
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
