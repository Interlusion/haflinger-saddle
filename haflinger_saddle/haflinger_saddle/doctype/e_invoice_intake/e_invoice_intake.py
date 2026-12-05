"""An intake: one received e-invoice, or one upload or e-mail without one (REQ-003-PRS-F001)."""

from frappe.model.document import Document

from haflinger_saddle import intake


class EInvoiceIntake(Document):
    def onload(self) -> None:
        # What was read, as escaped HTML, for the form to show (REQ-003-PRS-F001).
        self.set_onload("read_html", intake.read_values_html(self))
