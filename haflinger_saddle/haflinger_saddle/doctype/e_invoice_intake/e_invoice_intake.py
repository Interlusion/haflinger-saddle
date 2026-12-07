"""An intake: one received e-invoice, or one upload or e-mail without one (REQ-003-PRS-F001)."""

from frappe.model.document import Document

from haflinger_saddle import intake


class EInvoiceIntake(Document):
    def onload(self) -> None:
        # What was read, as escaped HTML, for the form to show (REQ-003-PRS-F001).
        self.set_onload("read_html", intake.read_values_html(self))
        # Its files, each with its link for download (REQ-003-PRS-F009).
        self.set_onload("files_html", intake.files_html(self))
        # The earlier record it names, as a link (REQ-003-PRS-F013, REQ-003-PRS-F014).
        self.set_onload("earlier_html", intake.earlier_html(self))
        # Its purchase invoice draft, as a link (REQ-003-PRS-F001).
        self.set_onload("draft_html", intake.draft_html(self))
        # The tax ID to offer for a supplier without one (REQ-003-PRS-F011).
        self.set_onload("tax_id_offer", intake.tax_id_offer(self))
        # Whether it is being read, for the form to offer Close and Read again otherwise
        # (REQ-003-PRS-F002).
        self.set_onload("being_read", intake.being_read(self.status, self.reading_started))
        # The warnings of an account the supplier doesn't hold, and of what is paid already, the
        # accounts to offer adding, and the Skonto (REQ-003-PRS-F019, REQ-003-PRS-F024,
        # REQ-003-PRS-F025).
        if self.read_values:
            notes = intake.read_notes(self.read_values, self.supplier)
            self.set_onload("haflinger_notes", notes.warnings)
            self.set_onload("haflinger_unknown_accounts", notes.unknown_accounts)
            self.set_onload("haflinger_skonto", notes.skonto)

    def validate(self) -> None:
        # What the app recorded, as the user sent it, before the intake works out its own.
        intake.what_was_received(self)
        intake.validate(self)

    def on_trash(self) -> None:
        # Not while its purchase invoice exists, for the Administrator too (REQ-003-PRS-NF001).
        intake.refuse_deletion(self)
