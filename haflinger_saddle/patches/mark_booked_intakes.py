"""Each intake whose purchase invoice, or the last amendment of it, is submitted is marked as
booked, as the app marks one at the submit now, so that the list of intakes leaves it out
(REQ-003-PRS-F001)."""

import frappe

from haflinger_saddle import intake


def execute() -> None:
    names = frappe.get_all(
        intake.DOCTYPE, filters={"purchase_invoice": ["is", "set"], "booked": 0}, pluck="name"
    )
    for name in names:
        invoice = frappe.db.get_value(intake.DOCTYPE, name, "purchase_invoice")
        if intake.last_invoice(invoice)[1] == 1:
            frappe.db.set_value(intake.DOCTYPE, name, "booked", 1, update_modified=False)
