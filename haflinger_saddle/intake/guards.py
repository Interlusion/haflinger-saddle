"""What only the app may change or delete: what an intake received and its draft's name
(REQ-003-PRS-NF001, REQ-003-PRS-NF002, REQ-003-PRS-NF003).
"""

from collections.abc import Iterable
from typing import Any

import frappe
from frappe import _
from frappe.model import no_value_fields, table_fields
from frappe.model.document import Document
from frappe.utils import escape_html

from haflinger_saddle.intake.common import DOCTYPE, PURCHASE_INVOICE, _intake_of


def what_was_received(doc: Document) -> None:
    """A save not by the app changes no value, row or table of the intake that the form shows
    read-only, for the Administrator too, the units' picks too once the intake doesn't wait
    (REQ-003-PRS-NF002), and no intake is made other than by upload and e-mail
    (REQ-003-PRS-NF003): refused, naming what it changes. Before the intake's own `validate`,
    which works out values of its own from the user's choice."""
    if doc.flags.by_app:
        return
    if doc.is_new():
        # Frappe makes the intake of an e-mail it receives (`email_append_to`) with these flags,
        # which no insert through the form or the API sets, and with its sender and subject
        # alone; a web form or an import sets them too, and may set more.
        if not (doc.flags.ignore_mandatory and doc.flags.ignore_permissions):
            frappe.throw(_("Intakes are made by upload and by e-mail."))
        besides = ("email_sender", "email_subject")
        _refuse_changes(doc, frappe.new_doc(DOCTYPE), waiting=False, besides=besides)
        return
    before = doc.get_doc_before_save()
    if before is not None:
        _refuse_changes(doc, before, waiting=before.status == "Waiting")


def _refuse_changes(
    doc: Document, before: Document, *, waiting: bool, besides: Iterable[str] = ()
) -> None:
    """Refused, naming each field, where the intake differs from `before` in what the app
    alone writes, other than the fields `besides`."""
    changed = [
        _(df.label or df.fieldname)
        for df in doc.meta.fields
        # Frappe counts a table among the fields without a value of their own.
        if (df.fieldtype in table_fields or df.fieldtype not in no_value_fields)
        and df.fieldname not in besides
        and _recorded(doc, df, waiting) != _recorded(before, df, waiting)
    ]
    if changed:
        note = _("The app alone records these values of the intake: {0}")
        frappe.throw(note.format(", ".join(changed)))


def _recorded(doc: Document, df: Any, waiting: bool) -> object:
    """What of the field the app alone writes: a read-only field's value; of a table, each
    row's values, or, where the user picks in it while the intake waits, its read-only ones."""
    if df.fieldtype in table_fields:
        child = frappe.get_meta(df.options)
        columns = [
            field.fieldname
            for field in child.fields
            if field.fieldtype not in no_value_fields
            and (df.read_only or field.read_only or not waiting)
        ]
        return [_values(row, columns) for row in doc.get(df.fieldname) or []]
    return _values(doc, [df.fieldname]) if df.read_only else None


def _values(doc: Document, fields: list[str]) -> tuple:
    """The fields' values as stored, an empty one as `None`."""
    stored = doc.get_valid_dict(convert_dates_to_str=True)
    return tuple(
        stored.get(field) if stored.get(field) not in ("", None) else None for field in fields
    )


def refuse_deletion(doc: Document) -> None:
    """No intake is deleted while its purchase invoice exists, nor once it was closed holding an
    e-invoice it read, also after it is read again, as a rejected invoice stays on record
    (REQ-003-PRS-NF001)."""
    if doc.purchase_invoice and frappe.db.exists(PURCHASE_INVOICE, doc.purchase_invoice):
        frappe.throw(
            _("The intake can't be deleted while its purchase invoice {0} exists.").format(
                escape_html(doc.purchase_invoice)
            )
        )
    if doc.closed_with_e_invoice:
        frappe.throw(
            _("A closed intake that holds an e-invoice stays on record, as a rejected invoice.")
        )


def refuse_draft_rename(
    invoice: Document,
    method: str | None = None,
    old: str | None = None,
    new: str | None = None,
    merge: bool = False,
) -> None:
    """Frappe's `before_rename` of a Purchase Invoice: one made from an intake, or amended from
    one, and one an intake names as earlier keep their names, which the intakes name; nor is
    another merged into one made from an intake, which would move its links there
    (REQ-003-PRS-NF002)."""
    if _intake_of(invoice) is not None:
        frappe.throw(_("A purchase invoice made from an intake keeps its name."))
    if frappe.db.exists(DOCTYPE, {"earlier_doctype": PURCHASE_INVOICE, "earlier": invoice.name}):
        frappe.throw(_("A purchase invoice an intake names keeps its name."))
    merged_into = merge and new and frappe.db.exists(PURCHASE_INVOICE, new)
    into = frappe.get_doc(PURCHASE_INVOICE, new) if merged_into else None
    if into is not None and _intake_of(into) is not None:
        frappe.throw(_("No purchase invoice is merged into one made from an intake."))
