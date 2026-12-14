"""Each File that an earlier version let share the file on disk of a file the app holds, an
intake's received or held file or a kept e-invoice, gets a file of its own (REQ-001-PRS-F006,
REQ-003-PRS-NF002): Frappe pointed the copy of a kept e-invoice e-mailed a second time at the
kept file, so that deleting the copies deleted it, and making one public moved it. A File the
patch can't give one stays as it was, logged, and the migration goes on."""

import frappe

from haflinger_saddle import intake, kept

TABLES = ("E-Invoice Intake File", "E-Invoice Intake Held File")


def execute() -> None:
    names = set(frappe.get_all(kept.ROW, filters={"file": ["is", "set"]}, pluck="file"))
    for table in TABLES:
        filters = {"parenttype": intake.DOCTYPE, "file": ["is", "set"]}
        names.update(frappe.get_all(table, filters=filters, pluck="file"))
    for name in sorted(names):
        url = frappe.db.get_value("File", name, "file_url")
        if not url:
            continue
        sharing = frappe.get_all(
            "File", filters={"file_url": url, "name": ["!=", name]}, pluck="name"
        )
        for other in (other for other in sharing if other not in names):
            frappe.db.savepoint("haflinger_unshared_file")
            try:
                intake.give_own_file(other)
            except Exception:  # noqa: BLE001 - one file the patch can't copy stops no migration
                frappe.db.rollback(save_point="haflinger_unshared_file")
                frappe.log_error(title=f"Haflinger Saddle: the file {other} still shares {url}")
