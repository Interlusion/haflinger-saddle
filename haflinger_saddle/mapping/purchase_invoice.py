"""An incoming e-invoice mapped to the values of its purchase invoice draft (REQ-003-PRS-F015).

`to_draft` takes the model the intake's reading rebuilds (ADR-005) and the precision of each
number field it fills, and gives the draft's values: the supplier's invoice number and dates, the
currency, whether it is a return, the payment schedule, the remarks, the lines with each one's
unit code and delivery note, the document and logistics charges as lines, and the additional
discount. What only ERPNext can look up, as the company, supplier,
units, items, accounts and taxes, the Frappe layer adds. A term the draft can't do without, a
number its field can't keep, and a type code the app makes no draft of are refused with a
`MappingError`, for the intake to wait with; a rate that had to be rounded is reported beside the
draft (REQ-001-PRS-NF001).
"""

import html
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import NamedTuple

from haflinger import (
    AllowanceCharge,
    Invoice,
    InvoiceLine,
    InvoiceReadError,
    LogisticsCharge,
    VatBreakdown,
    invoice_from_data,
    is_credit_note,
    read_skonto,
)

from haflinger_saddle.mapping.decimals import rounded, to_stored
from haflinger_saddle.mapping.errors import MappingError, Said
from haflinger_saddle.mapping.identifiers import compact
from haflinger_saddle.texts import N_

# BT-3: a commercial invoice, and a corrected one, which gives a return where its net total is
# negative.
_INVOICE = "380"
_CORRECTED = "384"
# The refusals of a type code the draft takes only as the operator makes it all the same, as
# `to_draft` makes them, which the Frappe layer tells apart (REQ-003-PRS-F015).
TYPE_CODE_REFUSALS = (
    N_(
        "The type code {0} is no invoice the app makes a draft of at once; Create draft makes an "
        "invoice of it"
    ),
    N_(
        "The type code {0} is no invoice the app makes a draft of at once; Create draft makes an "
        "invoice of it. It corrects {1} (BT-25): check that it isn't booked"
    ),
)
# BT-81: a direct debit, and a card, which the supplier collects, and cash (REQ-003-PRS-F024):
# none asks for a credit transfer.
_COLLECTED = ("49", "59", "48", "54", "55")
_CASH = "10"
# The longest text ERPNext's Data fields keep, as the supplier invoice number, a line's item name
# and the supplier's part number.
_DATA = 140
# A `<` that starts a tag, as a browser reads it (REQ-003-PRS-NF004).
_TAG = re.compile(r"<(?=[A-Za-z/!?])")


class Precisions(NamedTuple):
    """The decimal places of the purchase invoice's rate and quantity fields, of its amounts and
    of its lines' amounts, and the site's rounding method, by which ERPNext rounds an amount it
    computes."""

    rate: int
    quantity: int
    amount: int
    line_amount: int
    rounding: str


@dataclass(frozen=True)
class DraftLine:
    """A line of the draft; a document charge has no unit code, and takes ERPNext's Default Stock
    UOM. Its item name is cut to what the field keeps, and its description, HTML as ERPNext keeps
    it, holds the text whole, each line break kept. Its identifiers recognize its item, and its
    VAT category and rate its item tax template (REQ-003-PRS-F017, REQ-003-PRS-F020)."""

    item_name: str
    description: str
    supplier_part_no: str | None
    qty: Decimal
    unit_code: str | None
    rate: Decimal
    buyer_item_id: str | None = None
    gtin: str | None = None
    vat_category: str | None = None
    vat_rate: Decimal | None = None
    delivery_note: str | None = None
    delivery_note_date: date | None = None
    # The line's net amount (BT-131), signed as ERPNext stores it, where its rate isn't reported:
    # what ERPNext's amount of the line should be (REQ-003-PRS-F015).
    net_amount: Decimal | None = None
    # The app's own name for the line, as for a logistics charge without a description, which
    # the intake translates (REQ-001-PRS-NF004); the item name and description hold it in English.
    named: Said | None = None


@dataclass(frozen=True)
class ScheduleRow:
    """A row of the draft's payment schedule: a payment term's due date (BT-9), partial amount
    (BT-X-275) and terms (BT-20), as ERPNext stores text."""

    due_date: date
    amount: Decimal
    description: str | None


@dataclass(frozen=True)
class Draft:
    """The values of a purchase invoice draft, and the rates the mapping had to round; the VAT
    category and rate of its VAT breakdown group with the largest taxable amount, the first
    among equal ones, which its purchase taxes template follows (REQ-003-PRS-F020); and the item
    names of the lines of text it leaves out."""

    bill_no: str | None
    bill_date: date | None
    due_date: date | None
    currency: str
    is_return: bool
    remarks: tuple[Said, ...]
    lines: tuple[DraftLine, ...]
    discount_amount: Decimal | None
    reports: tuple[MappingError, ...]
    vat_category: str | None = None
    vat_rate: Decimal | None = None
    schedule: tuple[ScheduleRow, ...] = ()
    schedule_warning: Said | None = None
    left_out: tuple[str, ...] = ()
    # Notes on the draft, as that the e-invoice states no lines.
    notes: tuple[Said, ...] = ()


# The draft's fields that may hold each term, by their labels on the form, a line's with its
# table, so that a finding Haflinger names the term for names the field (REQ-001-PRS-F004,
# REQ-003-PRS-F006). A term the draft holds nowhere, or only in its remarks, names none.
_LINE = N_("Purchase Invoice Item")


class _OfLine(NamedTuple):
    """The label of a line's field, shown with its table."""

    label: str


# A line's VAT category and rate, in its item tax template, or in the purchase template where
# the line's VAT is the invoice's main one (REQ-003-PRS-F020).
_LINE_VAT = (_OfLine("Item Tax Template"), "Purchase Taxes and Charges Template")
TERM_LABELS: dict[str, str | _OfLine | tuple[str | _OfLine, ...]] = {
    "BT-1": "Supplier Invoice No",
    "BT-2": "Supplier Invoice Date",
    "BT-3": "Is Return (Debit Note)",
    "BT-5": "Currency",
    "BT-9": "Due Date",
    "BT-27": "Supplier",
    "BT-31": "Tax Id",
    "BT-44": "Company",
    "BT-92": "Additional Discount Amount",
    "BT-106": "Total",
    "BT-107": "Additional Discount Amount",
    "BT-109": "Net Total",
    "BT-110": "Total Taxes and Charges",
    "BT-112": "Grand Total",
    "BT-114": "Rounding Adjustment",
    "BT-118": "Purchase Taxes and Charges Template",
    "BT-119": "Purchase Taxes and Charges Template",
    "BT-129": _OfLine("Accepted Qty"),
    "BT-130": _OfLine("UOM"),
    "BT-131": _OfLine("Amount"),
    "BT-146": _OfLine("Rate"),
    "BT-151": _LINE_VAT,
    "BT-152": _LINE_VAT,
    "BT-153": _OfLine("Item Name"),
    "BT-154": _OfLine("Description"),
    "BT-155": _OfLine("Supplier Part No"),
}


def _field(term: str) -> str:
    """The label of the draft's field that holds the term, without its table: what a refusal on
    the term names, as a finding on it does (REQ-001-PRS-F004)."""
    held = TERM_LABELS[term]
    # An _OfLine is a tuple too.
    first = held if isinstance(held, str | _OfLine) else held[0]
    return first.label if isinstance(first, _OfLine) else first


# The fields of the draft that refusals of other terms name too.
_QUANTITY = _field("BT-129")
_IS_RETURN = _field("BT-3")
_RATE = _field("BT-146")
_ITEM_NAME = _field("BT-153")
_DISCOUNT = _field("BT-107")


# The fields of a draft of an e-invoice without lines that hold a term beside those above: each
# line's rate holds its VAT group's taxable amount (REQ-003-PRS-F015).
_WITHOUT_LINES: dict[str, str | _OfLine | tuple[str | _OfLine, ...]] = {"BT-116": _OfLine("Rate")}


def term_labels(
    terms: tuple[str, ...] | list[str],
    translate: Callable[[str], str] = str,
    *,
    without_lines: bool = False,
) -> list[str]:
    """The labels of the draft's fields that hold the terms, each once, in the terms' order, in
    the language `translate` gives, as Frappe's `_` (REQ-001-PRS-NF004); `without_lines` for the
    draft of an e-invoice without lines."""
    held_by = {**TERM_LABELS, **_WITHOUT_LINES} if without_lines else TERM_LABELS
    labels: list[str] = []
    for term in terms:
        held = held_by.get(term, ())
        for label in (held,) if isinstance(held, str | _OfLine) else held:
            labels.append(
                translate(N_("{0} ({1})")).format(
                    translate(label.label).strip(), translate(_LINE).strip()
                )
                if isinstance(label, _OfLine)
                else translate(label).strip()
            )
    return list(dict.fromkeys(labels))


def invoice_of_read(data: object) -> Invoice:
    """The model of what the intake read, rebuilt by Haflinger from the JSON the child wrote
    (ADR-005); refused, to be read again, where it is in a form Haflinger doesn't read back, as
    one an older version wrote."""
    try:
        return invoice_from_data(data)
    except InvoiceReadError as error:
        raise MappingError(
            N_(
                "What was read is in a form Haflinger doesn't read back ({0}); read the intake "
                "again"
            ),
            str(error),
        ) from None


def to_draft(invoice: Invoice, precisions: Precisions, *, any_type: bool = False) -> Draft:
    """The draft's values (REQ-003-PRS-F015). A credit note gives a return with its quantities
    and discount negative, and waits where its net total (BT-109) is negative already; an invoice
    `380` or `384`, or one without a type code, with a negative net total gives a return as
    stated; one without a type code is an invoice otherwise; another type code is refused, unless
    `any_type`, for the operator who makes the draft all the same, which gives an invoice."""
    if not invoice.currency_code:
        raise MappingError(
            N_("The e-invoice states no currency"), term="BT-5", field=_field("BT-5")
        )
    totals = invoice.totals
    net_total = totals.total_without_vat if totals is not None else None
    if not invoice.lines and net_total is None:
        raise MappingError(
            N_("The e-invoice has neither lines nor a total without VAT"),
            term="BG-25",
            field="Items",
        )
    text = [line for line in invoice.lines if _text_line(line)]
    priced = [line for line in invoice.lines if not _text_line(line)]
    if invoice.lines and not priced:
        raise MappingError(
            N_("The e-invoice has only lines of quantity 0 and amount 0"),
            term="BG-25",
            field="Items",
        )
    bill_no = no_tags(invoice.number) if invoice.number is not None else None
    if bill_no is not None and len(bill_no) > _DATA:
        raise MappingError(
            N_(
                "The invoice number is longer than the {0} characters ERPNext keeps, with each "
                "`<` that starts a tag written as `&lt;`"
            ),
            _DATA,
            term="BT-1",
            field=_field("BT-1"),
        )
    negative = net_total is not None and net_total < 0
    code = invoice.type_code
    if is_credit_note(code):
        if negative:
            raise MappingError(
                N_("The credit note {0} has a negative net total ({1})"),
                code,
                net_total,
                term="BT-109",
                field=_IS_RETURN,
            )
        is_return, sign = True, Decimal(-1)
    elif code in (_INVOICE, _CORRECTED, None) and negative:
        is_return, sign = True, Decimal(1)
    elif code in (_INVOICE, None) or any_type:
        is_return, sign = False, Decimal(1)
    else:
        corrected = _corrected(invoice)
        if code == _CORRECTED and corrected:
            raise MappingError(
                N_(
                    "The type code {0} is no invoice the app makes a draft of at once; Create "
                    "draft makes an invoice of it. It corrects {1} (BT-25): check that it isn't "
                    "booked"
                ),
                no_tags(str(code)),
                no_tags(", ".join(corrected)),
                term="BT-3",
                field=_IS_RETURN,
            )
        raise MappingError(
            N_(
                "The type code {0} is no invoice the app makes a draft of at once; Create draft "
                "makes an invoice of it"
            ),
            no_tags(str(code)),
            term="BT-3",
            field=_IS_RETURN,
        )
    reports: list[MappingError] = []
    notes: list[Said] = []
    if invoice.lines:
        lines = _lines(invoice, priced, precisions, sign, reports)
        discount = _discount(invoice, precisions, sign)
    else:
        # The groups' taxable amounts, or the net total, hold the document's allowances and
        # charges already.
        lines, note = _summary(invoice, precisions, sign, is_return)
        notes.append(note)
        discount = None
    schedule, schedule_warning = _schedule(invoice, precisions, is_return)
    # By size, also for a negative invoice; `max` keeps the first of equal ones.
    main = max(
        invoice.vat_breakdown, key=lambda group: abs(group.taxable_amount or 0), default=None
    )
    return Draft(
        bill_no=bill_no,
        bill_date=invoice.issue_date,
        due_date=invoice.due_date,
        currency=invoice.currency_code,
        is_return=is_return,
        remarks=_remarks(invoice, is_return),
        lines=tuple(lines),
        discount_amount=discount,
        reports=tuple(reports),
        vat_category=main.category_code if main else None,
        vat_rate=main.rate if main else None,
        schedule=schedule,
        schedule_warning=schedule_warning,
        left_out=tuple(_cut(line.item_name or "-") for line in text),
        notes=tuple(notes),
    )


def _lines(
    invoice: Invoice,
    priced: list[InvoiceLine],
    precisions: Precisions,
    sign: Decimal,
    reports: list[MappingError],
) -> list[DraftLine]:
    """The e-invoice's lines with a price, then its document charges and logistics charges."""
    # A line's row on the draft; while the intake waits, its place among the e-invoice's lines,
    # which the intake shows.
    places = [place for place, line in enumerate(invoice.lines, start=1) if not _text_line(line)]
    lines: list[DraftLine] = []
    for row, (place, line) in enumerate(zip(places, priced, strict=True), start=1):
        try:
            lines.append(_line(line, row, precisions, sign, reports))
        except MappingError as error:
            raise error.at(term=error.term, field=error.field, row=place) from None
    lines += [
        _charge(charge, row, precisions, sign)
        for row, charge in enumerate(invoice.charges, start=len(lines) + 1)
    ]
    lines += [
        _logistics_charge(charge, row, precisions, sign)
        for row, charge in enumerate(invoice.logistics_charges, start=len(lines) + 1)
    ]
    return lines


def _summary(
    invoice: Invoice,
    precisions: Precisions,
    sign: Decimal,
    is_return: bool,
) -> tuple[list[DraftLine], Said]:
    """The lines of an e-invoice without lines, as Factur-X MINIMUM and BASIC WL state one, and
    the note on them (REQ-003-PRS-F015): a line per group of its VAT breakdown, at the group's
    taxable amount (BT-116); without a breakdown, a line of its net total (BT-109), which the
    caller has checked is stated. Each of quantity 1, -1 on a return. A group without its taxable
    amount is refused, as the draft can't tell its share of the net total. A refusal names no
    row: the e-invoice has none."""
    # As stated: the item name and description are written as their fields keep text.
    shown = invoice.number or "-"
    qty = _stored(
        Decimal(-1 if is_return else 1), precisions.quantity, term="BG-25", field=_QUANTITY
    )
    groups = invoice.vat_breakdown
    for group in groups:
        if group.taxable_amount is None:
            raise MappingError(
                N_("A group of the VAT breakdown, {0} {1}, states no taxable amount"),
                group.category_code or "-",
                "-" if group.rate is None else _percent(group.rate),
                term="BT-116",
                field=_RATE,
            )
    if groups:
        lines: list[DraftLine] = []
        for group in groups:
            category = group.category_code or "-"
            named = (
                Said(N_("Invoice {0}, VAT {1}"), shown, category)
                if group.rate is None
                else Said(N_("Invoice {0}, VAT {1} {2} %"), shown, category, _percent(group.rate))
            )
            amount = group.taxable_amount or Decimal(0)
            lines.append(_summary_line(named, amount, qty, sign, precisions, "BT-116", group))
        note = Said(
            N_(
                "The e-invoice states no lines: the draft has a line for each VAT category and "
                "rate of its VAT breakdown; check it against the e-invoice's readable copy, such "
                "as the PDF"
            )
        )
        return lines, note
    totals = invoice.totals
    net_total = (totals.total_without_vat if totals is not None else None) or Decimal(0)
    named = Said(N_("Invoice {0}, net total"), shown)
    line = _summary_line(named, net_total, qty, sign, precisions, "BT-109", None)
    note = Said(
        N_(
            "The e-invoice states no lines: the draft has a line of its net total; check it "
            "against the e-invoice's readable copy, such as the PDF"
        )
    )
    return [line], note


def _summary_line(
    named: Said,
    amount: Decimal,
    qty: Decimal,
    sign: Decimal,
    precisions: Precisions,
    term: str,
    group: VatBreakdown | None,
) -> DraftLine:
    """A line of an e-invoice's totals: its amount, signed as ERPNext stores it, over the
    quantity."""
    rate = _stored(amount * sign / qty, precisions.rate, term=term, field=_RATE)
    return DraftLine(
        item_name=_cut(str(named)),
        description=as_html(str(named)),
        supplier_part_no=None,
        qty=qty,
        unit_code=None,
        rate=rate,
        vat_category=group.category_code if group else None,
        vat_rate=group.rate if group else None,
        named=named,
    )


def _percent(rate: Decimal) -> str:
    """A VAT rate as a name shows it: 19 for 19.00, 5.5 for 5.50, with a point in any language;
    Germany's rates are whole numbers."""
    return f"{rate.normalize():f}"


def _text_line(line: InvoiceLine) -> bool:
    """A line of text: of quantity 0, and a net amount (BT-131) of 0 or none, which the draft
    leaves out (REQ-003-PRS-F015)."""
    return line.quantity == 0 and not line.net_amount


def _corrected(invoice: Invoice) -> list[str]:
    """The numbers of the invoices the e-invoice corrects (BT-25)."""
    return [preceding.number for preceding in invoice.preceding_invoices if preceding.number]


def _shown(value: object) -> str:
    """A value in a warning, `-` where it is missing."""
    return "-" if value is None else str(value)


def _remarks(invoice: Invoice, is_return: bool) -> tuple[Said, ...]:
    """The numbers of the invoices the e-invoice names (BT-25), which a return or a corrected
    invoice (`384`) corrects and another refers to, as a debit note sent as an invoice; and the
    purchase order (BT-13) and the supplier's sales order (BT-14), each with its date
    (BT-X-147, BT-X-146)."""
    remarks: list[Said] = []
    corrected = _corrected(invoice)
    if corrected:
        corrects = is_return or invoice.type_code == _CORRECTED
        numbers = no_tags(", ".join(corrected))
        remarks.append(Said(N_("Corrects {0}") if corrects else N_("Refers to {0}"), numbers))
    # Each with its reference, its date or both.
    reference, day = invoice.purchase_order_reference, invoice.purchase_order_date
    if reference and day:
        remarks.append(Said(N_("Purchase order {0} of {1}"), no_tags(reference), day.isoformat()))
    elif reference:
        remarks.append(Said(N_("Purchase order {0}"), no_tags(reference)))
    elif day:
        remarks.append(Said(N_("Purchase order of {0}"), day.isoformat()))
    reference, day = invoice.sales_order_reference, invoice.sales_order_date
    if reference and day:
        remarks.append(
            Said(N_("Supplier's sales order {0} of {1}"), no_tags(reference), day.isoformat())
        )
    elif reference:
        remarks.append(Said(N_("Supplier's sales order {0}"), no_tags(reference)))
    elif day:
        remarks.append(Said(N_("Supplier's sales order of {0}"), day.isoformat()))
    return tuple(remarks)


def _schedule(
    invoice: Invoice, precisions: Precisions, is_return: bool
) -> tuple[tuple[ScheduleRow, ...], Said | None]:
    """The payment schedule of the payment terms the e-invoice states, where there are several
    or one with a partial amount: a row per term, where each has a due date and a partial amount,
    the due dates differ and the amounts add up to the grand total (BT-112), which the amount due
    (BT-115) equals; else none, and a warning naming the terms. None for a single term without a
    partial amount, which Haflinger lists for its discount terms, as BT-9 and BT-20 say it, and
    for a return, which has no schedule in ERPNext (REQ-003-PRS-F015)."""
    terms = invoice.payment_schedule
    single = len(terms) == 1 and terms[0].partial_amount is None
    if is_return or not terms or single:
        return (), None
    totals = invoice.totals
    grand = totals.total_with_vat if totals is not None else None
    due = totals.amount_due if totals is not None else None
    complete = [
        (term.due_date, term.partial_amount, term.description)
        for term in terms
        if term.due_date is not None and term.partial_amount is not None
    ]
    added = sum((amount for _, amount, _ in complete), Decimal(0))
    # Each way the terms fail, a text of its own, with the terms listed.
    listed = no_tags(
        "; ".join(f"{_shown(term.due_date)}: {_shown(term.partial_amount)}" for term in terms)
    )
    if len(complete) < len(terms):
        return (), Said(
            N_(
                "The payment terms (BT-9, BT-X-275) aren't the payment schedule, as a term has no "
                "due date or no partial amount: {0}"
            ),
            listed,
        )
    if len({day for day, _, _ in complete}) < len(terms):
        return (), Said(
            N_(
                "The payment terms (BT-9, BT-X-275) aren't the payment schedule, as two terms are "
                "due on one day: {0}"
            ),
            listed,
        )
    if grand is None or due != grand:
        return (), Said(
            N_(
                "The payment terms (BT-9, BT-X-275) aren't the payment schedule, as the amount due "
                "(BT-115) {0} isn't the grand total (BT-112) {1}: {2}"
            ),
            _shown(due),
            _shown(grand),
            listed,
        )
    if added != grand:
        return (), Said(
            N_(
                "The payment terms (BT-9, BT-X-275) aren't the payment schedule, as they add up to "
                "{0}, not the grand total (BT-112) {1}: {2}"
            ),
            added,
            grand,
            listed,
        )
    rows: list[ScheduleRow] = []
    for day, amount, description in complete:
        try:
            stored = to_stored(amount, precisions.amount, term="BT-X-275", field="Payment Amount")
        except MappingError as error:
            return (), Said(
                N_(
                    "The payment terms (BT-9, BT-X-275) aren't the payment schedule, as a partial "
                    "amount can't be stored ({0}): {1}"
                ),
                error,
                listed,
            )
        text = no_tags(description) if description else None
        rows.append(ScheduleRow(day, amount if stored is None else stored, text))
    return tuple(rows), None


def _stored(
    value: Decimal, precision: int, *, term: str, field: str, row: int | None = None
) -> Decimal:
    try:
        stored = to_stored(value, precision, term=term, field=field)
    except MappingError as error:
        raise error.at(term=term, field=field, row=row) from None
    assert stored is not None  # noqa: S101 - `to_stored` keeps a number a number
    return stored


def _signed(value: Decimal, sign: Decimal) -> Decimal:
    """The value times the sign; a zero has no sign on an invoice."""
    signed = value * sign
    return signed.copy_abs() if signed.is_zero() else signed


def _cut(text: str) -> str:
    return as_data(text)


def as_data(text: str) -> str:
    """Text from the e-invoice as an ERPNext Data field holds it: without tags, cut to its
    `_DATA` characters."""
    text = no_tags(text)
    return text if len(text) <= _DATA else text[: _DATA - 1] + "…"


def no_tags(text: str) -> str:
    """Text from an e-invoice as ERPNext stores it: each `<` that a browser reads as the start of
    a tag, before a letter, `/`, `!` or `?`, written as `&lt;` (REQ-003-PRS-NF004)."""
    return _TAG.sub("&lt;", text)


def as_html(text: str) -> str:
    """Text as ERPNext's description, which is HTML: its markup characters escaped, each line
    break kept."""
    return "<br>".join(html.escape(line, quote=False) for line in text.splitlines())


def _line(
    line: InvoiceLine, row: int, precisions: Precisions, sign: Decimal, reports: list[MappingError]
) -> DraftLine:
    if not line.item_name:
        raise MappingError(
            N_("The line has no item name"), term="BT-153", field=_ITEM_NAME, row=row
        )
    if line.quantity is None:
        raise MappingError(N_("The line has no quantity"), term="BT-129", field=_QUANTITY, row=row)
    if line.quantity == 0:
        raise MappingError(N_("The line's quantity is 0"), term="BT-129", field=_QUANTITY, row=row)
    if not line.unit_code:
        raise MappingError(
            N_("The line has no unit code"), term="BT-130", field=_field("BT-130"), row=row
        )
    qty = _stored(line.quantity, precisions.quantity, term="BT-129", field=_QUANTITY, row=row)
    reported = len(reports)
    rate = _rate(line, qty, row, precisions, reports, sign=sign)
    net_amount = line.net_amount
    return DraftLine(
        item_name=_cut(line.item_name),
        description=as_html(line.item_description or line.item_name),
        supplier_part_no=_cut(line.seller_item_id) if line.seller_item_id else None,
        qty=_signed(qty, sign),
        unit_code=line.unit_code,
        rate=rate,
        buyer_item_id=line.buyer_item_id,
        gtin=line.standard_item_id.value if line.standard_item_id else None,
        vat_category=line.vat_category_code,
        vat_rate=line.vat_rate,
        delivery_note=_delivery_note(line),
        delivery_note_date=line.delivery_note.date if line.delivery_note else None,
        net_amount=(
            _signed(net_amount, sign)
            if net_amount is not None and len(reports) == reported
            else None
        ),
    )


def _delivery_note(line: InvoiceLine) -> str | None:
    """The reference of the line's delivery note (BG-X-83), as a Data field holds it."""
    note = line.delivery_note
    return as_data(note.reference) if note is not None and note.reference else None


def _gives(amount: Decimal, net_amount: Decimal, precision: int, method: str) -> bool:
    """Whether the amount, rounded to ERPNext's line amounts' precision by the site's rounding
    method, as ERPNext then computes the line's amount, is the net amount."""
    try:
        return rounded(amount, precision, method) == net_amount
    except InvalidOperation:
        return False


def _rate(
    line: InvoiceLine,
    qty: Decimal,
    row: int,
    precisions: Precisions,
    reports: list[MappingError],
    *,
    sign: Decimal,
) -> Decimal:
    """The net price per its base quantity, where that times the quantity as ERPNext stores it,
    with the document's `sign`, rounded to the line amounts' precision by the site's rounding
    method, as ERPNext then computes the line's amount, gives the line's net amount so signed,
    and the rate field keeps it; else the net amount per the quantity, rounded to the field's
    precision and reported where it had to be. A rate ERPNext's columns can't hold is refused.
    ERPNext's default rounding rounds a negative half cent toward 0, Banker's Rounding to the
    even cent (REQ-003-PRS-F015)."""
    precision, amount_precision = precisions.rate, precisions.line_amount
    net_amount = line.net_amount
    base = Decimal(1) if line.base_quantity is None else line.base_quantity
    if base <= 0:
        raise MappingError(
            N_("The line's base quantity is {0}"), base, term="BT-149", field=_RATE, row=row
        )
    if line.net_price is not None:
        price = line.net_price / base
        if net_amount is None or _gives(
            price * qty * sign, net_amount * sign, amount_precision, precisions.rounding
        ):
            try:
                return _stored(price, precision, term="BT-146", field=_RATE, row=row)
            except MappingError:
                if net_amount is None:
                    raise
    if net_amount is None:
        raise MappingError(
            N_("The line has no net amount to take its rate from"),
            term="BT-131",
            field=_RATE,
            row=row,
        )
    price = net_amount / qty
    try:
        rate = price.quantize(Decimal(1).scaleb(-precision), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        raise MappingError(
            N_("The rate {0} is too large"), price, term="BT-131", field=_RATE, row=row
        ) from None
    rate = _stored(rate, precision, term="BT-131", field=_RATE, row=row)
    if rate != price:
        reports.append(
            MappingError(
                N_("The rate {0} is the net amount {1} per the quantity {2}, rounded"),
                rate,
                net_amount,
                qty,
                term="BT-131",
                field=_RATE,
                row=row,
            )
        )
    return rate


def _charge(charge: AllowanceCharge, row: int, precisions: Precisions, sign: Decimal) -> DraftLine:
    """A document charge (BG-21) as a line of quantity 1, named after its reason."""
    name = charge.reason or charge.reason_code
    if not name:
        raise MappingError(
            N_("The charge has neither reason nor reason code"),
            term="BT-104",
            field=_ITEM_NAME,
            row=row,
        )
    if charge.amount is None:
        raise MappingError(N_("The charge has no amount"), term="BT-99", field=_RATE, row=row)
    qty = _stored(Decimal(1), precisions.quantity, term="BT-99", field=_QUANTITY, row=row)
    rate = _stored(charge.amount, precisions.rate, term="BT-99", field=_RATE, row=row)
    return DraftLine(
        item_name=_cut(name),
        description=as_html(name),
        supplier_part_no=None,
        qty=_signed(qty, sign),
        unit_code=None,
        rate=rate,
        vat_category=charge.vat_category_code,
        vat_rate=charge.vat_rate,
    )


def _logistics_charge(
    charge: LogisticsCharge, row: int, precisions: Precisions, sign: Decimal
) -> DraftLine:
    """A logistics charge (BG-X-42), as a document charge: a line of quantity 1, named after its
    description."""
    # Without a description, the app's name for it, which the intake translates.
    named = None if charge.description else Said(N_("Logistics charge"))
    name = charge.description or str(named)
    if charge.amount is None:
        raise MappingError(
            N_("The logistics charge has no amount"), term="BT-X-272", field=_RATE, row=row
        )
    qty = _stored(Decimal(1), precisions.quantity, term="BG-X-42", field=_QUANTITY, row=row)
    rate = _stored(charge.amount, precisions.rate, term="BT-X-272", field=_RATE, row=row)
    return DraftLine(
        item_name=_cut(name),
        description=as_html(name),
        supplier_part_no=None,
        qty=_signed(qty, sign),
        unit_code=None,
        rate=rate,
        vat_category=charge.vat_category_code,
        vat_rate=charge.vat_rate,
        named=named,
    )


def _discount(invoice: Invoice, precisions: Precisions, sign: Decimal) -> Decimal | None:
    """The sum of the document allowances (BT-107), as the additional discount on the net
    total."""
    totals = invoice.totals
    if totals is not None and totals.allowance_total is not None:
        total = totals.allowance_total
    elif invoice.allowances:
        if any(allowance.amount is None for allowance in invoice.allowances):
            raise MappingError(
                N_("A document allowance has no amount"),
                term="BT-92",
                field=_DISCOUNT,
            )
        total = sum(
            (allowance.amount or Decimal(0) for allowance in invoice.allowances), Decimal(0)
        )
    else:
        return None
    stored = to_stored(total, precisions.amount, term="BT-107", field=_DISCOUNT)
    return None if stored is None else _signed(stored, sign)


@dataclass(frozen=True)
class CheckedTotal:
    """A total of the draft that ERPNext computes, by its field, and the e-invoice's, by its
    business term, in the signs ERPNext stores, and as the e-invoice writes it
    (REQ-003-PRS-F021)."""

    term: str
    field: str
    stated: Decimal
    as_written: Decimal


def checked_totals(invoice: Invoice, company_currency: str) -> tuple[CheckedTotal, ...]:
    """The e-invoice's net total (BT-109), VAT total (BT-110) and total with VAT (BT-112), for a
    credit note negative, as ERPNext stores a return, its VAT total in the company's currency
    (BT-111) where its VAT accounting currency (BT-6) is that, each where it states it; and,
    where it states its amount due (BT-115), its rounding amount (BT-114), 0 where it states
    none, which ERPNext's rounding adjustment gives its outstanding amount."""
    totals = invoice.totals
    if totals is None:
        return ()
    sign = Decimal(-1) if is_credit_note(invoice.type_code) else Decimal(1)
    stated = [
        ("BT-109", "net_total", totals.total_without_vat),
        ("BT-110", "total_taxes_and_charges", totals.vat_total),
        ("BT-112", "grand_total", totals.total_with_vat),
    ]
    if invoice.tax_currency_code == company_currency:
        stated.append(("BT-111", "base_total_taxes_and_charges", totals.vat_total_in_tax_currency))
    if totals.amount_due is not None:
        stated.append(("BT-114", "rounding_adjustment", totals.rounding_amount or Decimal(0)))
    return tuple(
        CheckedTotal(term, field, _signed(value, sign), value)
        for term, field, value in stated
        if value is not None
    )


def unknown_accounts(invoice: Invoice, known: set[str]) -> list[tuple[str, str | None]]:
    """Each account the e-invoice asks to be paid to by credit transfer (BT-84), compacted, that
    isn't among the `known` ones, with the payee's name (BT-59) where it isn't the seller
    (REQ-003-PRS-F019)."""
    instructions = invoice.payment_instructions
    # An invoice the supplier collects, or paid in cash, asks for no credit transfer
    # (REQ-003-PRS-F024).
    if (
        instructions is None
        or instructions.means_code in (*_COLLECTED, _CASH)
        or not asks_payment(invoice)
    ):
        return []
    payee = invoice.payee.name if invoice.payee else None
    if invoice.seller is not None and payee == invoice.seller.name:
        payee = None
    unknown: list[tuple[str, str | None]] = []
    for transfer in instructions.credit_transfers:
        account = compact(transfer.account_id)
        if account and account not in known and account not in (a for a, _ in unknown):
            unknown.append((account, payee))
    return unknown


def account_bics(invoice: Invoice) -> dict[str, str]:
    """The BIC (BT-86) the e-invoice states for each account it asks to be paid to by credit
    transfer (BT-84), both compacted (REQ-003-PRS-F019)."""
    instructions = invoice.payment_instructions
    bics: dict[str, str] = {}
    for transfer in instructions.credit_transfers if instructions else ():
        account, bic = compact(transfer.account_id), compact(transfer.provider_id)
        if account and bic:
            bics.setdefault(account, bic)
    return bics


def asks_payment(invoice: Invoice) -> bool:
    """Whether the e-invoice asks for a payment: it isn't a credit note, and its amount due
    (BT-115), where stated, is above 0 (REQ-003-PRS-F019)."""
    if is_credit_note(invoice.type_code):
        return False
    due = invoice.totals.amount_due if invoice.totals is not None else None
    return due is None or due > 0


def paid_already(invoice: Invoice) -> tuple[Decimal | None, str | None]:
    """What the e-invoice says was paid already (BT-113), where it is above 0, and the payment
    means code (BT-81) where it asks for a payment that the supplier collects, by direct debit
    or card, or that is made in cash (REQ-003-PRS-F024). The difference between BT-112 and
    BT-115 also holds the rounding amount (BT-114), so it doesn't tell what was paid."""
    totals = invoice.totals
    prepaid = totals.prepaid_amount if totals is not None else None
    paid = prepaid if prepaid is not None and prepaid > 0 else None
    code = invoice.payment_instructions.means_code if invoice.payment_instructions else None
    asked = code in (*_COLLECTED, _CASH) and asks_payment(invoice)
    return paid, code if asked else None


def is_cash(code: str | None) -> bool:
    """Whether the payment means code (BT-81) is cash."""
    return code == _CASH


@dataclass(frozen=True)
class DatedSkonto:
    """A discount for early payment the payment terms (BT-20) state in XRechnung's form: its
    percentage, its base amount where stated, its days, and its last day, the invoice date
    (BT-2) plus the days, or `None` where that gives no date (REQ-003-PRS-F025)."""

    percent: Decimal
    base_amount: Decimal | None
    days: int
    last_day: date | None


def skontos(invoice: Invoice) -> list[DatedSkonto]:
    """Each discount for early payment the payment terms state, in their order: BT-20, and the
    terms of each further payment term, which BT-20 holds only for the first."""
    texts = [invoice.payment_terms] if invoice.payment_terms else []
    for term in invoice.payment_schedule:
        if term.description and term.description not in texts:
            texts.append(term.description)
    dated: list[DatedSkonto] = []
    for skonto in read_skonto("\n".join(texts) or None):
        last_day = None
        if invoice.issue_date is not None:
            try:
                last_day = invoice.issue_date + timedelta(days=skonto.days)
            except OverflowError:
                last_day = None
        dated.append(DatedSkonto(skonto.percent, skonto.base_amount, skonto.days, last_day))
    return dated


def skonto_for_schedule(invoice: Invoice, *, today: date | None = None) -> DatedSkonto | None:
    """The discount that ends first, of those whose last day isn't before `today`, where each
    has a last day and applies to the whole amount due (BT-115), and that equals the grand total
    (BT-112), and none is 0 %: a row of ERPNext's payment schedule can hold it, as a percentage
    of the grand total (REQ-003-PRS-F025). None where each one's last day is past."""
    dated = skontos(invoice)
    totals = invoice.totals
    if not dated or totals is None or totals.amount_due is None:
        return None
    due = totals.amount_due
    if due != totals.total_with_vat:
        return None
    for skonto in dated:
        if skonto.last_day is None or skonto.base_amount not in (None, due):
            return None
    # ERPNext keeps no discount date on a row without a discount.
    if any(skonto.percent <= 0 for skonto in dated):
        return None
    current = [
        skonto
        for skonto in dated
        if today is None or (skonto.last_day is not None and skonto.last_day >= today)
    ]
    return min(current, key=lambda skonto: skonto.last_day or date.max, default=None)
