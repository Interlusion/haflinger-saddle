"""Each kept e-invoice stored by version 0.1.0, a file of its own on disk whose hash is the
SHA-256 of its bytes, gets the hash the app gives one now, with the File's name, so that it
leaves the disk with its record also where another kept e-invoice has the same bytes
(REQ-003-PRS-F009). One whose file on disk another File points at as well keeps its hash."""

import re

import frappe

from haflinger_saddle import kept

_SHA256 = re.compile(r"[0-9a-f]{64}")


def execute() -> None:
    for name in set(frappe.get_all(kept.ROW, filters={"file": ["is", "set"]}, pluck="file")):
        file = frappe.db.get_value("File", name, ["content_hash", "file_url"], as_dict=True)
        if not file or not _SHA256.fullmatch(file.content_hash or ""):
            continue
        if frappe.db.exists("File", {"file_url": file.file_url, "name": ["!=", name]}):
            continue
        own_hash = f"{file.content_hash}-{name}"
        frappe.db.set_value("File", name, "content_hash", own_hash, update_modified=False)
