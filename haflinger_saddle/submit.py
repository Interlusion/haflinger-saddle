"""The e-invoice made at submit (REQ-002-PRS-F002, REQ-002-PRS-F003, REQ-002-PRS-F013,
REQ-002-PRS-NF001).

A sales invoice submitted with the e-invoice profile EN 16931 or XRechnung, unless it is an
opening or a consolidated invoice, gets its e-invoice once ERPNext, every app and every Server
Script have done what they do before the submit, so that it holds the invoice as submitted: the
invoice gathered and mapped, the values other apps add through the hook
`haflinger_saddle_before_write`, written as CII by Haflinger, which checks it against the
official rules of its profile, and for a company in Germany checked under German VAT law
(REQ-001-PRS-F009). Where a step refuses or the German check has a blocking finding, the submit
fails with every refusal and finding, its rule or business term, severity and text, and the
field and row the mapping names, and Frappe rolls back the transaction, so that the invoice stays
a draft. Otherwise the e-invoice is kept with the invoice (REQ-001-PRS-F005) and the German
check's other findings are shown. All of it ends within `TIME_LIMIT` seconds: each of
Haflinger's calls gets the time that remains, and a step that ends past it refuses the submit.

Not yet, of REQ-001-PRS-F004: a finding shown with the ERPNext field its business term came
from, and the messages kept on the invoice until the next attempt.
"""

import time
from collections.abc import Iterable, Sequence
from typing import NamedTuple, NoReturn

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import escape_html
from haflinger import (
    Finding,
    Invoice,
    InvoiceReadError,
    InvoiceWriteError,
    check_german_vat,
    write_cii,
)

from haflinger_saddle import gather, invoice_fields, kept
from haflinger_saddle.mapping.errors import MappingError
from haflinger_saddle.mapping.sales_invoice import to_invoice

# Seconds for making the e-invoice, below the 120 a Frappe bench gives a web request.
TIME_LIMIT = 60.0
# Functions of other apps that add values to the model before it is written (REQ-002-PRS-F013).
HOOK = "haflinger_saddle_before_write"
_PROFILES = ("EN 16931", "XRechnung")
_BLOCKING = frozenset({"fatal", "error"})


class EInvoiceRefusedError(frappe.ValidationError):
    """The e-invoice can't be made: the submit fails."""


class Made(NamedTuple):
    """An e-invoice made and checked, with the German VAT check's findings, none blocking."""

    content: bytes
    findings: tuple[Finding, ...]


class _Section(NamedTuple):
    heading: str | None
    items: Sequence[str]


def on_submit(doc: Document, method: str | None = None) -> None:
    """Make the sales invoice's e-invoice, where it gets one, and keep it, or refuse the
    submit."""
    if not frappe.get_meta(doc.doctype).has_field(invoice_fields.PROFILE):
        return
    profile = doc.get(invoice_fields.PROFILE)
    if profile not in _PROFILES or doc.get("is_opening") == "Yes" or doc.get("is_consolidated"):
        return
    made = make_e_invoice(doc, profile)
    kept.keep(doc, made.content, f"{doc.name}.xml")
    if made.findings:
        frappe.msgprint(
            _html([_Section(_("German VAT check"), [_finding(f) for f in made.findings])]),
            title=_("E-invoice made, with findings"),
            indicator="orange",
        )


def make_e_invoice(doc: Document, profile: str) -> Made:
    """The sales invoice's e-invoice in the profile, made and checked; refuses the submit where
    that fails."""
    deadline = time.monotonic() + TIME_LIMIT
    try:
        model = to_invoice(
            gather.sales_invoice_records(
                doc,
                profile=profile,
                default_mode_of_payment=invoice_fields.default_mode_of_payment(),
            )
        )
    except MappingError as error:
        _refuse([_Section(None, [_refusal(error)])], deadline)
    except InvoiceWriteError as error:
        _refuse([_Section(None, [escape_html(str(error))])], deadline)
    model = _before_write(doc, model, deadline)
    try:
        content = write_cii(model, timeout=_remaining(deadline))
    except InvoiceWriteError as error:
        _refuse(
            [
                _Section(None, [escape_html(str(error))]),
                _Section(_("Official rules"), [_finding(f) for f in error.findings]),
            ],
            deadline,
        )
    findings: tuple[Finding, ...] = ()
    if frappe.db.get_value("Company", doc.get("company"), "country") == "Germany":
        try:
            findings = check_german_vat(content, timeout=_remaining(deadline))
        except InvoiceReadError as error:
            _refuse([_Section(_("German VAT check"), [escape_html(str(error))])], deadline)
        if any(finding.flag in _BLOCKING for finding in findings):
            _refuse([_Section(_("German VAT check"), [_finding(f) for f in findings])], deadline)
    _remaining(deadline)  # the last step, too, ended within the time limit
    return Made(content, findings)


def _before_write(doc: Document, model: Invoice, deadline: float) -> Invoice:
    """The model as each function under the hook returns it, in the order of the apps."""
    for path in frappe.get_hooks(HOOK):
        try:
            model = frappe.get_attr(path)(doc, model)
        except Exception as error:  # noqa: BLE001 - any app's failure refuses, with its message
            if isinstance(error, frappe.ValidationError):
                # Shown by the function already, and here again with its name.
                frappe.clear_last_message()
            failed = _("{0} failed: {1}").format(path, str(error))
            _refuse([_Section(HOOK, [escape_html(failed)])], deadline)
        if not isinstance(model, Invoice):
            returned = _("{0} returned {1}, not the invoice").format(path, repr(model))
            _refuse([_Section(HOOK, [escape_html(returned)])], deadline)
    return model


def _remaining(deadline: float) -> float:
    """The seconds left of the time limit; refuses the submit where none are."""
    left = deadline - time.monotonic()
    if left <= 0:
        _refuse([], deadline)
    return left


def _refuse(sections: list[_Section], deadline: float) -> NoReturn:
    """Fail the submit with the sections, after the time limit where it is reached."""
    if time.monotonic() >= deadline:
        limit = _("Making the e-invoice took longer than its time limit of {0} seconds.")
        sections = [_Section(None, [limit.format(f"{TIME_LIMIT:g}")]), *sections]
    frappe.throw(
        _("The e-invoice can't be made, so the invoice isn't submitted.")
        + _html([section for section in sections if section.items]),
        exc=EInvoiceRefusedError,
        title=_("No e-invoice"),
    )


def _refusal(error: MappingError) -> str:
    """The mapping's refusal, with the business term, field and row it names."""
    where = ", ".join(
        part
        for part in (
            error.field,
            _("row {0}").format(error.row) if error.row is not None else None,
        )
        if part
    )
    label = " ".join(part for part in (error.term, f"({where})" if where else None) if part)
    return escape_html(f"{label}: {error.reason}" if label else error.reason)


def _finding(finding: Finding) -> str:
    return escape_html(f"{finding.rule} ({finding.flag}): {finding.text}")


def _html(sections: Iterable[_Section]) -> str:
    return "".join(
        (f"<p><strong>{escape_html(section.heading)}</strong></p>" if section.heading else "")
        + "<ul>"
        + "".join(f"<li>{item}</li>" for item in section.items)
        + "</ul>"
        for section in sections
    )
