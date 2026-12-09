"""Each file the app holds that an earlier version stored, an intake's received or held file or a
kept e-invoice, gets what the app gives one now (REQ-003-PRS-F009): a file of its own on disk,
copied where another File points at the same file on disk, as Frappe's copy of an e-mail's
attachment of the same bytes does, and the SHA-256 of its bytes with the File's name as its hash,
which no other File has. Version 0.1.0 stored an intake's files with Frappe's MD5, which Frappe
shares among all Files of the same bytes, and a kept e-invoice with its SHA-256 alone. A file
that can't be copied, as a PDF Frappe's check now refuses, stays as it was, logged, and the
migration goes on."""

import os

import frappe
from frappe.core.doctype.file.utils import generate_file_name

from haflinger_saddle import intake, kept

TABLES = ("E-Invoice Intake File", "E-Invoice Intake Held File")
_PRIVATE = "/private/files/"


def execute() -> None:
    names = set(frappe.get_all(kept.ROW, filters={"file": ["is", "set"]}, pluck="file"))
    for table in TABLES:
        filters = {"parenttype": intake.DOCTYPE, "file": ["is", "set"]}
        names.update(frappe.get_all(table, filters=filters, pluck="file"))
    for name in sorted(names):
        frappe.db.savepoint("haflinger_own_file")
        try:
            _own(name)
        except Exception:  # noqa: BLE001 - one file the patch can't copy stops no migration
            frappe.db.rollback(save_point="haflinger_own_file")
            frappe.log_error(title=f"Haflinger Saddle: the file {name} keeps its shared hash")


def _own(name: str) -> None:
    if not frappe.db.exists("File", name):
        return
    file = frappe.get_doc("File", name)
    if kept.hash_owner(file.content_hash) == name or not file.exists_on_disk():
        return
    content = file.get_content(encodings=())
    checksum = kept.sha256(content)
    values = {"content_hash": f"{checksum}-{name}"}
    if frappe.db.exists("File", {"file_url": file.file_url, "name": ["!=", name]}):
        # A name free in the folder the URL names, which `is_private` of an old File may not.
        folder, shared = os.path.split(file.file_url)
        disk_name = generate_file_name(shared, checksum[-6:], file.file_url.startswith(_PRIVATE))
        if disk_name == shared or f"{folder}/" not in ("/files/", _PRIVATE):
            raise ValueError(f"No free name beside {file.file_url}")
        file.file_url = f"{folder}/{disk_name}"
        file._content = content
        file.write_file()
        values["file_url"] = file.file_url
        frappe.db.set_value(
            kept.ROW, {"file": name}, "file_url", file.file_url, update_modified=False
        )
    frappe.db.set_value("File", name, values, update_modified=False)
