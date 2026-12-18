"""What the intake's modules share: the doctype names, the texts shown and stored, the app's saves
(REQ-003-PRS-NF002) and their rollback.
"""

import json
from typing import Any

import frappe
from frappe.model.document import Document
from frappe.utils import strip_html_tags

DOCTYPE = "E-Invoice Intake"
# The longest seller name, invoice number and file name the intake's own fields show, and the
# longest other text from a received file or about it, as a reason or a finding's text; what was
# read keeps them whole. Escaped, such a text stays within its column's 64 KB.
_SHOWN = 140
_TEXT = 8000
# What makes a text markup, escaped; `&` is left as it is, so that a search for a name such as
# "Example GmbH & Co. KG" finds it, and an entity it starts is shown as text all the same.
_MARKUP = str.maketrans({"<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})
# What an intake that came by e-mail keeps of it, on each intake it gives.
_EMAIL = ("communication", "email_sender", "email_subject", "email_date")


def _refusal_text(error: Exception) -> str:
    """Frappe's or ERPNext's refusal as text, on one line and without tags. For a permission,
    the message Frappe logged, which says why, as the field linking a record the user may not
    use, else the one in its flags, which only names the right; the error itself often holds
    none. Frappe's messages and flag are cleared, done with."""
    said = str(error)
    if isinstance(error, frappe.PermissionError):
        logged = [
            entry.get("message")
            for entry in frappe.get_message_log()
            if isinstance(entry, dict) and entry.get("message")
        ]
        flagged = frappe.flags.pop("error_message", None)
        said = (logged[-1] if logged else None) or flagged or said
    frappe.clear_messages()
    return " ".join(strip_html_tags(str(said)).split()) or type(error).__name__


def last_invoice(name: str) -> tuple[str, int | None]:
    """The purchase invoice, or the last amendment of it, and its docstatus; `None` where it is
    gone."""
    invoice = name
    while (docstatus := frappe.db.get_value(PURCHASE_INVOICE, invoice, "docstatus")) == 2:
        amended = frappe.db.get_value(PURCHASE_INVOICE, {"amended_from": invoice}, "name")
        if not amended:
            break
        invoice = amended
    return invoice, docstatus


def _roll_back(save_point: str) -> None:
    try:
        frappe.db.rollback(save_point=save_point)
    except Exception:  # noqa: BLE001 - the database ended the transaction, the savepoint too
        frappe.db.rollback()


def _remove(files: list[Document]) -> None:
    """The files the job wrote, gone from disk, where their records are rolled back: each is a
    file of its own, which no other record points at (`kept.write_own`)."""
    for file in files:
        file.delete_file_data_content()


def _seller(doc: Document) -> dict[str, Any]:
    return (json.loads(doc.read_values) if doc.read_values else {}).get("seller") or {}


def _cut(text: str, length: int) -> str:
    return text if len(text) <= length else text[: length - 1] + "…"


def _shown(value: object) -> str | None:
    """A name or number from a received file as the intake's own fields show it: cut to
    `_SHOWN` characters, and its markup escaped."""
    if value is None:
        return None
    return _cut(str(value), _SHOWN).translate(_MARKUP)


def _text(value: object) -> str:
    """Any other text from a received file or about it, as `_shown`, cut to `_TEXT`."""
    return _cut(str(value), _TEXT).translate(_MARKUP)


PURCHASE_INVOICE = "Purchase Invoice"
PURCHASE_TAXES = "Purchase Taxes and Charges Template"
ITEM_TAX = "Item Tax Template"


def _save(doc: Document, **kwargs: Any) -> Document:
    """The intake saved by the app, which alone writes what it recorded (REQ-003-PRS-NF002),
    without a version, which would copy what was read, the user's changes alone kept."""
    doc.flags.by_app = True
    kwargs.setdefault("ignore_version", True)
    try:
        return doc.save(**kwargs)
    finally:
        doc.flags.by_app = False


def _insert(doc: Document, **kwargs: Any) -> Document:
    """The intake made by the app, from an upload or an e-mail (REQ-003-PRS-NF002)."""
    doc.flags.by_app = True
    try:
        return doc.insert(**kwargs)
    finally:
        doc.flags.by_app = False


def _intake_of(invoice: Document) -> tuple[str, str] | None:
    """The intake, and what it read, of the draft or of the invoice it was amended from."""
    name: str | None = invoice.name
    for _step in range(20):
        if not name:
            return None
        found = frappe.db.get_value(
            DOCTYPE, {"purchase_invoice": name}, ["name", "read_values"], as_dict=True
        )
        if found and found.read_values:
            return found.name, found.read_values
        name = (
            invoice.amended_from
            if name == invoice.name
            else frappe.db.get_value(PURCHASE_INVOICE, name, "amended_from")
        )
    return None
