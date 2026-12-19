"""A sales invoice put together: its own terms and references, and its parts.

`to_invoice` maps the records to an `Invoice`, each term from its stored value or the derivation
its requirement names, and empty where that is empty (REQ-001-PRS-F001). A return, which ERPNext
stores with negative quantities and amounts, is stated with them positive. What the e-invoice
can't state is refused (REQ-002-PRS-F011).
"""

from collections.abc import Mapping
from decimal import Decimal

from haflinger import Invoice, Period, PrecedingInvoice

from haflinger_saddle.mapping.errors import MappingError, Text
from haflinger_saddle.mapping.sales_invoice.labels import (
    BUYER_REFERENCE,
    ITEMS,
    LABELS,
    PROFILE_LABEL,
    SALES_ORDER,
    TAX_LABELS,
    TAXES,
)
from haflinger_saddle.mapping.sales_invoice.lines import mapped_lines
from haflinger_saddle.mapping.sales_invoice.parties import buyer_of, delivery_of, seller_of
from haflinger_saddle.mapping.sales_invoice.payment import payment_instructions, payment_terms
from haflinger_saddle.mapping.sales_invoice.records import (
    Records,
    against_label,
    amount_precisions,
    date_of,
    is_debit_note,
    number_of,
    rows_of,
    signed,
    text_of,
    ticked,
)
from haflinger_saddle.mapping.sales_invoice.totals import allowances_of, totals_of, vat_breakdown
from haflinger_saddle.texts import N_

# BT-24 for each e-invoice profile (REQ-002-PRS-F001), as Haflinger writes them.
_SPECIFICATIONS = {
    "EN 16931": "urn:cen.eu:en16931:2017",
    "XRechnung": "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0",
}
# BT-23 for XRechnung, Peppol's billing process.
_XRECHNUNG_PROCESS = "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0"
# BT-3: a commercial invoice, and a credit note for a return.
_INVOICE, _CREDIT_NOTE = "380", "381"
# The one kind of tax row the mapping states.
_ON_NET_TOTAL = N_("On Net Total")


def _sales_order(invoice: Mapping[str, object]) -> str | None:
    """BT-14: the sales order the invoice's lines come from, where each line that names one
    names the same."""
    orders = {
        order
        for row, values in enumerate(rows_of(invoice, "items", ITEMS), 1)
        if (order := text_of(values, "sales_order", term="BT-14", label=SALES_ORDER, row=row))
    }
    return orders.pop() if len(orders) == 1 else None


def invoicing_period(records: Records) -> Period | None:
    """BG-14: "From Date" and "To Date" where both are set, else the period of the delivery notes
    the lines come from, where they are of several days."""
    invoice = records["invoice"]
    start = date_of(invoice, "from_date", term="BT-73")
    end = date_of(invoice, "to_date", term="BT-74")
    if start is not None and end is not None:
        return Period(start=start, end=end)
    if (notes := records["delivery_period"]) is not None:
        return Period(start=notes[0], end=notes[1])
    return None


def _preceding_invoices(records: Records, adjusts: bool) -> tuple[PrecedingInvoice, ...]:
    """BG-3: for a return or a debit note, the invoice it returns against or adjusts, with its
    posting date."""
    if not adjusts:
        return ()
    returned = records["returned_invoice"]
    invoice = records["invoice"]
    number = text_of(invoice, "return_against", term="BT-25", label=against_label(invoice))
    issue_date = (
        date_of(
            returned,
            "posting_date",
            term="BT-26",
            # The posting date of the invoice it returns against or adjusts.
            label=LABELS["posting_date"],
        )
        if returned is not None
        else None
    )
    if number is None and issue_date is None:
        return ()
    return (PrecedingInvoice(number=number, issue_date=issue_date),)


def _refuse_cases(invoice: Mapping[str, object], records: Records, is_return: bool) -> None:
    """Stop where the e-invoice can't state the invoice as the books hold it
    (REQ-002-PRS-F011)."""
    precisions = records["precisions"]
    if ticked(invoice, "is_cash_or_non_trade_discount", term="BG-20"):
        label = LABELS["is_cash_or_non_trade_discount"]
        raise MappingError(
            N_("{0} is ticked: the discount changes the grand total apart from the lines"),
            Text(label),
            term="BG-20",
            field=label,
        )
    if is_debit_note(invoice) and text_of(invoice, "return_against") is None:
        label = LABELS["adjustment_against"]
        raise MappingError(
            N_("{0} is empty: a debit note names the invoice it adjusts"),
            Text(label),
            term="BT-25",
            field=label,
        )
    if not number_of(invoice, "write_off_amount", precisions, "invoice", term="BT-115").is_zero():
        label = LABELS["write_off_amount"]
        raise MappingError(
            N_("{0} is set: the amount due would differ from the totals"),
            Text(label),
            term="BT-115",
            field=label,
        )
    discount = number_of(invoice, "discount_amount", precisions, "invoice", term="BT-107")
    if signed(discount, is_return) < 0:
        label = LABELS["discount_amount"]
        raise MappingError(
            N_("{0} is negative: a surcharge, which the discount's allowances can't state"),
            Text(label),
            term="BT-107",
            field=label,
        )
    for number, tax in enumerate(rows_of(invoice, "taxes", TAXES), 1):
        label = TAX_LABELS["charge_type"]
        charge_type = text_of(tax, "charge_type", term="BG-23", label=label, row=number)
        if charge_type != _ON_NET_TOTAL:
            raise MappingError(
                N_("{0} is {2}: the e-invoice states VAT {1} only")
                if charge_type
                else N_("{0} is empty: the e-invoice states VAT {1} only"),
                Text(label),
                Text(_ON_NET_TOTAL),
                Text(charge_type or ""),
                term="BG-23",
                field=label,
                row=number,
            )
        label = TAX_LABELS["included_in_print_rate"]
        if ticked(tax, "included_in_print_rate", term="BT-146", label=label, row=number):
            raise MappingError(
                N_("{0} is ticked: the e-invoice states prices without VAT"),
                Text(label),
                term="BT-146",
                field=label,
                row=number,
            )


def to_invoice(records: Records) -> Invoice:
    """The sales invoice as Haflinger's `Invoice`."""
    invoice, profile = records["invoice"], records["profile"]
    specification = _SPECIFICATIONS.get(profile)
    if specification is None:
        raise MappingError(
            N_("The e-invoice profile {0} makes no e-invoice"),
            repr(profile),
            term="BT-24",
            field=PROFILE_LABEL,
        )
    grand_total_places = records["precisions"]["invoice"]["grand_total"]
    # An amount field of more places gives its value with two, or is refused (REQ-002-PRS-F010).
    records = {**records, "precisions": amount_precisions(records["precisions"])}  # pyright: ignore[reportAssignmentType]
    is_return = ticked(invoice, "is_return", term="BT-3")
    currency = text_of(invoice, "currency", term="BT-5")
    company_currency = text_of(
        records["company"], "default_currency", term="BT-6", label=N_("Default Currency (Company)")
    )
    # BT-6: the company's currency, where the invoice is in another.
    tax_currency = company_currency if company_currency not in {None, currency} else None
    _refuse_cases(invoice, records, is_return)
    issue_date = date_of(invoice, "posting_date", term="BT-2")
    # As `term_labels` takes them too.
    lines = mapped_lines(records)
    allowances = allowances_of(lines)
    totals = totals_of(
        records,
        is_return,
        lines,
        allowances,
        currency=currency,
        tax_currency=tax_currency,
        grand_total_places=grand_total_places,
    )
    vat_total = totals.vat_total if totals.vat_total is not None else Decimal(0)
    return Invoice(
        number=text_of(invoice, "name", term="BT-1"),
        issue_date=issue_date,
        type_code=_CREDIT_NOTE if is_return else _INVOICE,  # BT-3
        currency_code=currency,  # BT-5
        tax_currency_code=tax_currency,  # BT-6
        due_date=date_of(invoice, "due_date", term="BT-9"),
        buyer_reference=text_of(invoice, BUYER_REFERENCE, term="BT-10"),
        purchase_order_reference=text_of(invoice, "po_no", term="BT-13"),
        sales_order_reference=_sales_order(invoice),  # BT-14
        payment_terms=payment_terms(records, issue_date=issue_date, totals=totals),  # BT-20
        business_process=_XRECHNUNG_PROCESS if profile == "XRechnung" else None,  # BT-23
        specification_id=specification,  # BT-24
        # BG-3, for a return or a debit note.
        preceding_invoices=_preceding_invoices(records, is_return or is_debit_note(invoice)),
        seller=seller_of(records),  # BG-4
        buyer=buyer_of(records),  # BG-7
        delivery=delivery_of(records),  # BG-13
        invoicing_period=invoicing_period(records),  # BG-14
        payment_instructions=payment_instructions(records, is_return),  # BG-16
        allowances=allowances,  # BG-20
        totals=totals,  # BG-22
        vat_breakdown=vat_breakdown(records, lines, vat_total, is_return),  # BG-23
        lines=tuple(line["line"] for line in lines),  # BG-25
    )
