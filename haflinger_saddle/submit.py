"""The e-invoice made at submit (REQ-002-PRS-F002, REQ-002-PRS-F003, REQ-002-PRS-F013,
REQ-002-PRS-NF001), and its problems shown (REQ-001-PRS-F004).

A sales invoice submitted with the e-invoice profile EN 16931 or XRechnung, unless it is an
opening or a consolidated invoice, gets its e-invoice before the submit writes anything, so that
a refusal leaves a draft also where the caller goes on, as Auto Repeat does: the invoice
gathered and mapped, the values other apps add through the hook `haflinger_saddle_before_write`,
written as CII by Haflinger, which checks it against the official rules of its profile, and for
a company in Germany checked under German VAT law (REQ-001-PRS-F009). Where a step refuses or
the German check has a blocking finding, the submit fails with every refusal and finding. Once
the invoice is submitted, it is mapped again: where a step after this app's, such as a Server
Script or another app's handler, changed what the e-invoice states, or none ran before the
submit, as with `ignore_validate`, the e-invoice is made then, in the profile validation would
have given it, and a refusal there relies on the caller's rollback; where the caller goes on
instead, as Auto Repeat, a refusal or any other error in making or keeping it leaves the note that
the invoice is submitted without an e-invoice (REQ-002-PRS-F003). For EN 16931 the ZUGFeRD PDF
is made then too, from the invoice as it is submitted, and where it can't be, the XML stays the
e-invoice; where the setting asks, the submit is refused instead: for a missing program before
the submit writes anything, for another cause once the XML is kept, so that a caller that goes
on keeps it (REQ-002-PRS-F005). The e-invoice is kept with the invoice (REQ-001-PRS-F005) and the
German check's other findings are shown. The app's work of one submit, before it and after, ends
within `TIME_LIMIT` seconds together: each of Haflinger's calls gets the time that remains, and
a step that ends past it refuses the submit.

A refusal of the mapping names its business term, field and row; a finding its rule, severity
and text, with the fields the mapping filled its terms from (`term_labels`), also where another
app's function set the term. The messages of the last attempt stay in Frappe's cache, which the
rollback leaves as it is and Frappe's clearing keeps (`persistent_cache_keys`), until the next
attempt; those of an attempt that completed are kept once it is committed, for `KEPT_FOR`
seconds. They belong to the invoice created when they were kept, as a rolled-back insert or a
deletion gives its name to the next. The invoice's form shows them.

A draft's form asks `check` whether its e-invoice can be made as it is saved
(REQ-002-PRS-F018): the same steps up to and with the German VAT check, without printing and
without keeping anything, each refusal and finding given with the field it names and the record
and field it leads to (`term_targets`, `refusal_target`).
"""

import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import NamedTuple, NoReturn

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import escape_html, get_datetime
from haflinger import (
    Finding,
    Invoice,
    InvoiceReadError,
    InvoiceWriteError,
    check_german_vat,
    write_cii,
)
from rq.timeouts import BaseTimeoutException

from haflinger_saddle import gather, invoice_fields, kept, texts
from haflinger_saddle.database import ends_the_transaction
from haflinger_saddle.mapping.errors import MappingError
from haflinger_saddle.mapping.sales_invoice import (
    COPIED_FIELDS,
    Records,
    Target,
    check_seller_named,
    invoice_refusal_target,
    refusal_target,
    term_labels,
    term_targets,
    to_invoice,
)
from haflinger_saddle.zugferd import NoZugferdPdfError, missing_program, zugferd_pdf

# Seconds for making the e-invoice, below the 120 a Frappe bench gives a web request.
TIME_LIMIT = 60.0
# Functions of other apps that add values to the model before it is written (REQ-002-PRS-F013).
HOOK = "haflinger_saddle_before_write"
# The cache's key of the messages of a sales invoice's last attempt, before its name.
ATTEMPT = "haflinger_saddle:last_attempt:"
# Seconds the messages of an attempt that completed are kept.
KEPT_FOR = 7 * 24 * 3600
_PROFILES = ("EN 16931", "XRechnung")
_BLOCKING = frozenset({"fatal", "error"})
# The e-invoice made before the submit, until it is kept.
_MADE = "haflinger_e_invoice"
# The seconds of the time limit used before the submit.
_SPENT = "haflinger_e_invoice_seconds"


class EInvoiceRefusedError(frappe.ValidationError):
    """The e-invoice can't be made: the submit fails."""


class Made(NamedTuple):
    """An e-invoice made and checked, with the German VAT check's findings, none blocking, the
    fields the terms came from, the model as the mapping gave it, before other apps' functions,
    and the model the CII was written from, after them."""

    content: bytes  # the CII
    findings: tuple[Finding, ...]
    labels: dict[str, str]
    mapped: Invoice
    records: Records
    written: Invoice


class _Section(NamedTuple):
    """A heading and its items: a refusal of the mapping, a finding with the labels of the
    fields its terms came from, or a text."""

    heading: str | None
    items: Sequence[MappingError | Finding | str]
    labels: Mapping[str, str] | None = None


class _RefusedError(Exception):
    """The e-invoice can't be made, for the reasons in the sections; with what the mapping
    read, where it was read."""

    def __init__(self, sections: list[_Section], records: Records | None) -> None:
        super().__init__()
        self.sections = sections
        self.records = records


def _profile(doc: Document) -> str | None:
    """The profile the invoice's e-invoice is made in; None where it gets none."""
    profile = doc.get(invoice_fields.PROFILE)
    if profile not in _PROFILES or doc.get("is_opening") == "Yes" or doc.get("is_consolidated"):
        return None
    return profile


def before_submit(doc: Document, method: str | None = None) -> None:
    """Make the sales invoice's e-invoice, where it gets one, or refuse the submit; the messages
    replace those of the last attempt."""
    doc.flags.pop(_MADE, None)
    doc.flags.pop(_SPENT, None)
    if not frappe.get_meta(doc.doctype).has_field(invoice_fields.PROFILE):
        return
    frappe.cache.delete_value(ATTEMPT + doc.name)
    profile = _profile(doc)
    if profile is not None:
        started = time.monotonic()
        made = _attempt(doc, profile, started + TIME_LIMIT)
        # A program the ZUGFeRD PDF lacks, refused before the submit writes anything, where the
        # settings ask (REQ-002-PRS-F005).
        required = profile == "EN 16931" and invoice_fields.zugferd_pdf_required()
        if required and (missing := missing_program(doc.doctype)) is not None:
            _refuse_without_pdf(doc, missing, made)
        doc.flags[_MADE] = made
        doc.flags[_SPENT] = time.monotonic() - started


def on_submit(doc: Document, method: str | None = None) -> None:
    """Keep the e-invoice made before the submit, made again where the invoice changed since,
    for EN 16931 as the ZUGFeRD PDF where it can be made, else as the XML, the submit refused
    once it is kept where the settings ask, and show the German VAT check's other findings."""
    made: Made | None = doc.flags.pop(_MADE, None)
    deadline = time.monotonic() + TIME_LIMIT - doc.flags.pop(_SPENT, 0.0)
    if not frappe.get_meta(doc.doctype).has_field(invoice_fields.PROFILE):
        return
    if made is None:
        # Submitted without validation, as `before_submit` would: these messages replace those
        # of the last attempt, and the fields validation fills at submit are filled, without
        # running the document's handlers of a change twice.
        frappe.cache.delete_value(ATTEMPT + doc.name)
        if values := invoice_fields.taken_at_submit(doc):
            doc.update(values)
            frappe.db.set_value(doc.doctype, doc.name, values, update_modified=False)
    profile = _profile(doc)
    if profile is None:
        return
    try:
        _keep_e_invoice(doc, profile, made, deadline)
    except BaseException as error:
        # Any error stops the submit; a caller that goes on, as Auto Repeat, commits it written
        # without an e-invoice, which the form then says. A refusal keeps a note of its own.
        if not isinstance(error, EInvoiceRefusedError):
            _say_gone_on(doc, escape_html(str(error) or type(error).__name__))
        raise


def _keep_e_invoice(doc: Document, profile: str, made: Made | None, deadline: float) -> None:
    """The e-invoice kept, once the submit is written: `made` before it where the invoice is
    unchanged, else made again; for EN 16931 the ZUGFeRD PDF where it can be made, else the XML;
    refused where the settings ask; and the German VAT check's other findings shown."""
    if made is None or not _unchanged(doc, profile, made):
        made = _attempt(doc, profile, deadline, written=True)
    without_pdf = None
    if profile == "EN 16931":
        try:
            pdf = zugferd_pdf(doc, made.content, lambda: deadline - time.monotonic())
        except NoZugferdPdfError as error:
            without_pdf = error
            if invoice_fields.zugferd_pdf_required():
                # A caller that rolls back, as the form does, keeps nothing; one that goes on,
                # as Auto Repeat does, keeps the XML.
                kept.keep(doc, made.content, f"{doc.name}.xml")
                _refuse_without_pdf(doc, error, made, written=True)
        else:
            kept.keep(doc, pdf, f"{doc.name}.pdf")
    if profile != "EN 16931" or without_pdf is not None:
        kept.keep(doc, made.content, f"{doc.name}.xml")
    sections = []
    if without_pdf is not None:
        sections.append(_Section(_("No ZUGFeRD PDF"), [_why(without_pdf)]))
    if made.findings:
        sections.append(_Section(_("German VAT check"), made.findings, made.labels))
    if sections:
        intro = (
            _("The e-invoice is the XML, as there is no ZUGFeRD PDF.")
            if without_pdf is not None
            else _("The e-invoice is made, with these findings.")
        )
        message = intro + _html(sections)
        # A missing program, the same at every submit, is shown at the top of the form alone
        # (REQ-002-PRS-F005).
        if made.findings or without_pdf is None or not without_pdf.missing:
            frappe.msgprint(message, title=_("E-invoice made, with messages"), indicator="orange")
        # Not where the submit is rolled back after all.
        frappe.db.after_commit.add(lambda: _remember(doc, message, refused=False))


def _why(error: NoZugferdPdfError) -> str:
    """The step and its cause; for a missing program, which the administrator installs, that
    the user tells them (REQ-002-PRS-F005)."""
    if error.missing:
        return _("{0}: {1}. Tell the administrator, who installs it.").format(
            error.step, error.cause
        )
    return _("{0}: {1}").format(error.step, error.cause)


def _refuse_without_pdf(
    doc: Document, error: NoZugferdPdfError, made: Made, *, written: bool = False
) -> None:
    """The submit refused, as the settings ask, where the ZUGFeRD PDF can't be made, with the
    step and its cause and the German VAT check's other findings, the message kept; where the
    submit was `written`, with the XML kept, another kept once a caller that goes on commits it
    (REQ-002-PRS-F005)."""
    setting = _("Refuse the submit without the ZUGFeRD PDF")
    sections = [_Section(_("No ZUGFeRD PDF"), [_why(error)])]
    if made.findings:
        sections.append(_Section(_("German VAT check"), made.findings, made.labels))
    message = _(
        "The e-invoice's ZUGFeRD PDF can't be made, so the invoice isn't submitted, as the "
        "setting {0} asks."
    ).format(escape_html(setting)) + _html(sections)
    _remember(doc, message, refused=True)
    if written:
        # Committed all the same, by a caller that goes on, as Auto Repeat: submitted with the
        # XML.
        gone_on = _(
            "The invoice is submitted with the XML as its e-invoice: the setting {0} refused the "
            "submit, but what submitted it went on."
        ).format(escape_html(setting)) + _html(sections)
        frappe.db.after_commit.add(lambda: _remember(doc, gone_on, refused=False))
    frappe.throw(message, exc=EInvoiceRefusedError, title=_("No e-invoice"))


def _attempt(doc: Document, profile: str, deadline: float, *, written: bool = False) -> Made:
    """The e-invoice made by the deadline, or the submit refused with the messages kept; where
    the submit was `written`, another kept once a caller that goes on commits it
    (REQ-002-PRS-F003)."""
    try:
        return _make_e_invoice(doc, profile, deadline)
    except _RefusedError as refused:
        if written:
            gone_on = _(
                "The invoice is submitted without an e-invoice: it was refused, but what "
                "submitted the invoice went on. Cancel and amend the invoice to make one."
            ) + _html(refused.sections)
            _note_once_committed(doc, gone_on)
        message = (
            _("The e-invoice can't be made, so the invoice isn't submitted.")
            + _html(refused.sections)
            + "<p>"
            + _(
                "Correct what is named, then submit it again. An invoice that needs no "
                "e-invoice gets the E-invoice profile None."
            )
            + "</p>"
        )
        _remember(doc, message, refused=True)
        frappe.throw(message, exc=EInvoiceRefusedError, title=_("No e-invoice"))


def _say_gone_on(doc: Document, cause: str) -> None:
    """The note kept once a caller that goes on, as Auto Repeat, commits the invoice written
    without an e-invoice, as an error other than a refusal stopped making or keeping it
    (REQ-002-PRS-F003, REQ-002-PRS-F013)."""
    gone_on = _(
        "The invoice is submitted without an e-invoice: making it stopped ({0}), but what "
        "submitted the invoice went on. Cancel and amend the invoice to make one."
    ).format(cause)
    _note_once_committed(doc, gone_on)


def _note_once_committed(doc: Document, note: str) -> None:
    """The note that the invoice is submitted without an e-invoice, kept once a caller that goes
    on commits, where the invoice is then submitted and has no kept e-invoice: a rollback to a
    savepoint, as Frappe's automation makes around a step, keeps the callbacks of commit, a
    deadlock undoes the submit itself, and an error can come after the e-invoice is kept."""

    def keep_note() -> None:
        kept_rows = {"parenttype": doc.doctype, "parent": doc.name, "parentfield": kept.TABLE}
        if frappe.db.get_value(doc.doctype, doc.name, "docstatus") == 1 and not frappe.db.exists(
            kept.ROW, kept_rows
        ):
            _remember(doc, note, refused=True)

    frappe.db.after_commit.add(keep_note)


def _unchanged(doc: Document, profile: str, made: Made) -> bool:
    """Whether the invoice still maps to the model the e-invoice was made from."""
    try:
        return to_invoice(_records(doc, profile)) == made.mapped
    except MappingError, InvoiceWriteError:
        return False


def _records(doc: Document, profile: str) -> Records:
    return gather.sales_invoice_records(
        doc, profile=profile, default_mode_of_payment=invoice_fields.default_mode_of_payment()
    )


def _make_e_invoice(doc: Document, profile: str, deadline: float) -> Made:
    """The sales invoice's e-invoice in the profile, made and checked by the deadline; raises
    `_RefusedError` where that fails."""
    records: Records | None = None
    try:
        records = _records(doc, profile)
        mapped = to_invoice(records)
    except MappingError as error:
        _refuse([_Section(None, [error])], deadline, records)
    except InvoiceWriteError as error:
        _refuse([_Section(None, [str(error)])], deadline, records)
    labels = term_labels(records, _)
    model = _before_write(doc, mapped, deadline, records)
    try:
        # With what other apps added, such as a seller identifier (REQ-002-PRS-F017).
        check_seller_named(records, model)
    except MappingError as error:
        _refuse([_Section(None, [error])], deadline, records)
    try:
        content = write_cii(model, timeout=_remaining(deadline, records))
    except InvoiceWriteError as error:
        # Haflinger's summary, in English, only where no findings follow, as they name the same
        # rules (REQ-001-PRS-F004).
        sections = (
            [_Section(_("Official rules"), error.findings, labels)]
            if error.findings
            else [_Section(None, [str(error)])]
        )
        _refuse(sections, deadline, records)
    findings: tuple[Finding, ...] = ()
    if frappe.db.get_value("Company", doc.get("company"), "country") == "Germany":
        try:
            findings = check_german_vat(content, timeout=_remaining(deadline, records))
        except InvoiceReadError as error:
            _refuse([_Section(_("German VAT check"), [str(error)])], deadline, records)
        if any(finding.flag in _BLOCKING for finding in findings):
            _refuse([_Section(_("German VAT check"), findings, labels)], deadline, records)
    _remaining(deadline, records)  # the CII, too, was written and checked within the time limit
    return Made(content, findings, labels, mapped, records, model)


@frappe.whitelist()
def last_attempt(name: str) -> dict[str, object] | None:
    """The messages of the sales invoice's last attempt, as its form shows them: `message` in
    HTML, and whether the attempt was `refused`; None where it left none."""
    frappe.has_permission("Sales Invoice", "read", name, throw=True)
    attempt = frappe.cache.get_value(ATTEMPT + name, use_local_cache=False)
    created = frappe.db.get_value("Sales Invoice", name, "creation")
    # Not those of another invoice that had this name.
    if not attempt or not created or get_datetime(attempt.get("created")) != get_datetime(created):
        return None
    return {"message": attempt["message"], "refused": attempt["refused"]}


# Who may change a record a line of the draft's check leads to, named to a user who may not, by
# a role that may in ERPNext as installed (REQ-002-PRS-F018); others by the System Manager.
@frappe.whitelist(methods=["GET"])
def check(name: str) -> dict[str, object] | None:
    """Whether the draft sales invoice's e-invoice can be made as it is saved, for its form's box
    (REQ-002-PRS-F018): made as the submit makes it, up to and with the German VAT check, without
    printing the ZUGFeRD PDF and without keeping anything. The `profile`; the refusals and
    blocking findings, which stop the submit, as `problems`, and the other findings as `notes`,
    one line per field, each with the `field` it names, its `message`, its `references`, the
    `target` it leads to and a `hint`: who may change that record where the user may not, or to
    save the draft again where it copies the field; and the buyer's electronic `address` (BT-49)
    where the e-invoice can be made and states one. None for an invoice that isn't a draft or
    gets no e-invoice. A GET request, which Frappe doesn't commit."""
    doc = frappe.get_doc("Sales Invoice", name)
    doc.check_permission("read")
    if doc.docstatus != 0 or not frappe.get_meta(doc.doctype).has_field(invoice_fields.PROFILE):
        return None
    # What the submit takes from the customer where the draft still lacks it, as the profile.
    doc.update(invoice_fields.taken_at_submit(doc))
    profile = _profile(doc)
    if profile is None:
        return None
    # For the functions of other apps, which change nothing outside the model then
    # (REQ-002-PRS-F013); what they show isn't shown at each opening of the draft.
    doc.flags.haflinger_check = True
    shown = len(frappe.local.message_log)
    address = None
    try:
        made = _make_e_invoice(doc, profile, time.monotonic() + TIME_LIMIT)
    except _RefusedError as refused:
        lines = _lines(doc, refused.sections, refused.records)
    else:
        lines = _lines(doc, [_Section(None, made.findings, made.labels)], made.records)
        # As the e-invoice states it, with what other apps changed (REQ-002-PRS-F013).
        buyer = made.written.buyer
        if buyer is not None and buyer.electronic_address is not None:
            address = buyer.electronic_address.value
    finally:
        del frappe.local.message_log[shown:]
    # A program the ZUGFeRD PDF lacks, which the submit refuses before printing where the
    # settings ask (REQ-002-PRS-F005).
    required = profile == "EN 16931" and invoice_fields.zugferd_pdf_required()
    if required and (missing := missing_program(doc.doctype)) is not None:
        lines.append((True, _line(None, [_why(missing)], None)))
    return {
        "profile": profile,
        "problems": [line for blocking, line in lines if blocking],
        "notes": [line for blocking, line in lines if not blocking],
        "address": address,
    }


def _lines(
    doc: Document, sections: Iterable[_Section], records: Records | None
) -> list[tuple[bool, dict[str, object]]]:
    """The draft's check's lines of the sections' items, as `check` gives them, each with
    whether it stops the submit: a refusal or a blocking finding does. The items that name the
    same field and lead to the same record's field are one line, which stops the submit where one
    of them does; a finding's message holds its rule and text, without its severity, which the
    box shows by listing the blocking lines apart (REQ-002-PRS-F018)."""
    targets: dict[str, Target] | None = None
    groups: dict[object, tuple[bool, str | None, list[tuple[str, bool]], Target | None]] = {}
    for section in sections:
        for item in section.items:
            if isinstance(item, MappingError):
                where = ", ".join(
                    part
                    for part in (
                        _(item.field).strip() if item.field else None,
                        _("Row {0}").format(item.row) if item.row is not None else None,
                    )
                    if part
                )
                reason = item.said(_)
                message = f"{item.term}: {reason}" if item.term else reason
                target = (
                    refusal_target(records, item)
                    if records is not None
                    else invoice_refusal_target(doc.as_dict(), item)
                )
                blocking, field = True, where or None
            elif isinstance(item, Finding):
                if targets is None:
                    targets = _term_targets(records)
                target = next((targets[t] for t in item.terms if t in targets), None)
                message = f"{item.rule}: {item.text}"
                field = _finding_fields(item, section.labels or {})
                blocking = item.flag in _BLOCKING
            else:
                blocking, field, message, target = True, None, item, None
            # A line of its own where it names no field.
            key = (field, target) if field is not None else len(groups)
            stops, _field, messages, _target = groups.get(key, (False, field, [], target))
            if (message, blocking) not in messages:
                messages.append((message, blocking))
            groups[key] = (stops or blocking, field, messages, target)
    fields: dict[Target, bool] = {}
    return [
        # The messages that stop the submit before the others, so that a blocking line reads as
        # what blocks.
        (
            blocking,
            _line(
                field,
                list(dict.fromkeys(m for m, b in sorted(messages, key=lambda m: not m[1]))),
                target,
                # Only a line that blocks says that the e-invoice needs a value.
                empty=(lambda target: _empty(doc, target, fields)) if blocking else None,
            ),
        )
        for blocking, field, messages, target in groups.values()
    ]


def _term_targets(records: Records | None) -> dict[str, Target]:
    """The field each term leads to; none where the mapping's lines are refused."""
    if records is None:
        return {}
    try:
        return term_targets(records)
    except MappingError:
        return {}


def _line(
    field: str | None,
    messages: list[str],
    target: Target | None,
    *,
    empty: Callable[[Target], bool] | None = None,
) -> dict[str, object]:
    """A line of the draft's check, leading to a record that is there and the user may read;
    with, as its hint, who may change that record, by role, where the user may not, and else, for
    a field the invoice copies, to save the draft again after correcting it. Where `empty` says
    the field it leads to is empty, it says so, its messages following as the references."""
    hint = None
    if target is not None and not frappe.db.exists(target.doctype, target.name):
        target = None
    if target is not None:
        if not frappe.has_permission(target.doctype, "write", target.name):
            hint = _(texts.MAY_NOT_CHANGE).format(
                _(target.doctype), _(texts.WHO_MAY.get(target.doctype, "System Manager"))
            )
            if not frappe.has_permission(target.doctype, "read", target.name):
                target = None
        elif (target.doctype, target.field) in COPIED_FIELDS:
            hint = _(
                "The invoice copies it when it is saved: save the invoice after correcting it."
            )
    if target is not None and empty is not None and empty(target):
        message, references = _("is empty; the e-invoice needs a value"), messages
    else:
        message, references = messages[0], messages[1:]
    return {
        "field": field,
        "message": message,
        "references": references,
        "target": target._asdict() if target is not None else None,
        "hint": hint,
    }


def _empty(doc: Document, target: Target, known: dict[Target, bool]) -> bool:
    """Whether the field a line leads to is empty: on the invoice checked, as `check` mapped it,
    on another record as saved; a table without rows is. A field of a row is taken as filled, as
    the line names the row's, not the table's. Each field read once per check, in `known`."""
    if target.row is not None:
        return False
    if target not in known:
        if target.doctype == doc.doctype and target.name == doc.name:
            value = doc.get(target.field)
        elif (table := frappe.get_meta(target.doctype).get_field(target.field)) is not None and (
            table.fieldtype in frappe.model.table_fields
        ):
            rows = {"parent": target.name, "parenttype": target.doctype}
            value = [None] * frappe.db.count(table.options, rows | {"parentfield": target.field})
        else:
            value = frappe.db.get_value(target.doctype, target.name, target.field)
        known[target] = (
            value is None or value == [] or (isinstance(value, str) and not value.strip())
        )
    return known[target]


def forget_all_attempts() -> None:
    frappe.cache.delete_keys(ATTEMPT)


def _remember(doc: Document, message: str, *, refused: bool) -> None:
    frappe.cache.set_value(
        ATTEMPT + doc.name,
        {"message": message, "refused": refused, "created": str(doc.creation)},
        expires_in_sec=None if refused else KEPT_FOR,
    )


def _before_write(doc: Document, model: Invoice, deadline: float, records: Records) -> Invoice:
    """The model as each function under the hook returns it, in the order of the apps."""
    for path in frappe.get_hooks(HOOK):
        try:
            model = frappe.get_attr(path)(doc, model)
        except Exception as error:
            # The database's, or the end of the job's time, stop the submit as without the app
            # (REQ-002-PRS-F013), as for printing.
            if isinstance(error, BaseTimeoutException) or ends_the_transaction(error):
                raise
            if isinstance(error, frappe.ValidationError):
                # Shown by the function already, and here again with its name.
                frappe.clear_last_message()
            failed = _("{0} failed: {1}").format(path, str(error))
            _refuse([_Section(HOOK, [failed])], deadline, records)
        if not isinstance(model, Invoice):
            returned = _("{0} returned {1}, not the invoice").format(path, repr(model))
            _refuse([_Section(HOOK, [returned])], deadline, records)
    return model


def _remaining(deadline: float, records: Records | None = None) -> float:
    """The seconds left of the time limit; refuses the submit where none are."""
    left = deadline - time.monotonic()
    if left <= 0:
        _refuse([], deadline, records)
    return left


def _refuse(sections: list[_Section], deadline: float, records: Records | None) -> NoReturn:
    """Refuse with the sections, after the time limit where it is reached."""
    if time.monotonic() >= deadline:
        limit = _("Making the e-invoice took longer than its time limit of {0} seconds.")
        sections = [_Section(None, [limit.format(f"{TIME_LIMIT:g}")]), *sections]
    raise _RefusedError([section for section in sections if section.items], records)


def _refusal(error: MappingError) -> str:
    """The mapping's refusal in the user's language, with the business term, field and row it
    names (REQ-001-PRS-NF004)."""
    where = ", ".join(
        part
        for part in (
            _(error.field).strip() if error.field else None,
            _("Row {0}").format(error.row) if error.row is not None else None,
        )
        if part
    )
    label = " ".join(part for part in (error.term, f"({where})" if where else None) if part)
    reason = error.said(_)
    return escape_html(f"{label}: {reason}" if label else reason)


def finding_message(finding: Finding, labels: Mapping[str, str]) -> str:
    """The finding's rule, severity and text, with the fields its terms came from where the
    mapping filled any from a field; as text."""
    fields = _finding_fields(finding, labels)
    where = f", {fields}" if fields else ""
    return f"{finding.rule} ({finding.flag}){where}: {finding.text}"


def _finding_fields(finding: Finding, labels: Mapping[str, str]) -> str | None:
    """The labels of the fields the finding's terms came from, where the mapping filled any."""
    fields = list(dict.fromkeys(labels[term] for term in finding.terms if term in labels))
    return "; ".join(fields) if fields else None


def _item_html(item: MappingError | Finding | str, labels: Mapping[str, str] | None) -> str:
    if isinstance(item, MappingError):
        return _refusal(item)
    if isinstance(item, Finding):
        return escape_html(finding_message(item, labels or {}))
    return escape_html(item)


def _html(sections: Iterable[_Section]) -> str:
    return "".join(
        (f"<p><strong>{escape_html(section.heading)}</strong></p>" if section.heading else "")
        + "<ul>"
        + "".join(f"<li>{_item_html(item, section.labels)}</li>" for item in section.items)
        + "</ul>"
        for section in sections
    )
