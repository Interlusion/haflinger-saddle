"""Each intake an earlier version closed holding an e-invoice it read is marked so, as the app
marks one it closes now, so that it stays on record also once it is read again
(REQ-003-PRS-NF001)."""

import frappe

from haflinger_saddle import intake


def execute() -> None:
    frappe.db.set_value(
        intake.DOCTYPE,
        {"status": "Closed", "read_values": ["is", "set"], "closed_with_e_invoice": 0},
        "closed_with_e_invoice",
        1,
        update_modified=False,
    )
