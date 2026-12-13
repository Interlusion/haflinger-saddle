"""An intake: one received e-invoice, or one upload or e-mail without one (REQ-003-PRS-F001)."""

import frappe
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
        # The tax ID to offer for a supplier without one, to a user who may change suppliers
        # (REQ-003-PRS-F011).
        if self.supplier and frappe.has_permission("Supplier", "write", doc=self.supplier):
            self.set_onload("tax_id_offer", intake.tax_id_offer(self))
        # The steps the form offers, each where the user may take it and the server takes it:
        # Close, Read again, Create draft, Create supplier (REQ-003-PRS-F002, REQ-003-PRS-F012,
        # REQ-003-PRS-F015).
        may_change = self.has_permission("write")
        may_create = frappe.has_permission("Supplier", "create")
        offers = intake.offers(
            self, may_change=bool(may_change), may_create_supplier=bool(may_create)
        )
        self.set_onload("offers", offers)
        # What the operator does next, of what the user may do (REQ-003-PRS-F001).
        next_step = intake.next_step(
            self, may_change=bool(may_change), may_create_supplier=bool(may_create)
        )
        self.set_onload("next_step", next_step)
        # Whether it is being read, for the form to offer nothing meanwhile (REQ-003-PRS-F002).
        self.set_onload("being_read", intake.being_read(self.reading_started))
        # The warnings of an account the supplier doesn't hold, and of what is paid already, the
        # accounts to offer adding, and the Skonto (REQ-003-PRS-F019, REQ-003-PRS-F024,
        # REQ-003-PRS-F025).
        if self.read_values:
            notes = intake.read_notes(self.read_values, self.supplier)
            self.set_onload("haflinger_notes", notes.warnings)
            # For its supplier, while it offers to add to it (REQ-003-PRS-F019).
            accounts = intake.offered(notes.unknown_accounts)
            if accounts and not intake.offers_for_supplier(self):
                accounts = []
            self.set_onload("haflinger_unknown_accounts", accounts)
            # The bank of each, by the BIC the e-invoice states, for the bank account
            # (REQ-003-PRS-F019).
            self.set_onload("haflinger_banks", {a: notes.banks.get(a) for a in accounts})
            self.set_onload("haflinger_skonto", notes.skonto)

    def validate(self) -> None:
        # What the app recorded, as the user sent it, before the intake works out its own.
        intake.what_was_received(self)
        intake.validate(self)

    def before_rename(self, old: str, new: str, merge: bool = False) -> None:
        # Its name is the one its files, jobs and other intakes name (REQ-003-PRS-NF002).
        frappe.throw(frappe._("An intake keeps its name."))

    def before_discard(self) -> None:
        # It stays as the app recorded it (REQ-003-PRS-NF002).
        frappe.throw(frappe._("An intake isn't discarded."))

    def on_trash(self) -> None:
        # Not while its purchase invoice exists, nor once it was closed holding an e-invoice, for
        # the Administrator too (REQ-003-PRS-NF001).
        intake.refuse_deletion(self)
