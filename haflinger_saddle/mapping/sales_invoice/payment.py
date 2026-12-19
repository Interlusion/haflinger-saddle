"""The payment terms and instructions of a sales invoice (REQ-002-PRS-F020), with Skonto
(REQ-002-PRS-F016) and the mode of payment (REQ-002-PRS-F014)."""

from collections.abc import Mapping
from datetime import date
from typing import NamedTuple

from haflinger import (
    CreditTransfer,
    InvoiceWriteError,
    PaymentInstructions,
    Skonto,
    Totals,
    skonto_terms,
)

from haflinger_saddle.mapping.errors import MappingError, Text
from haflinger_saddle.mapping.identifiers import compact
from haflinger_saddle.mapping.sales_invoice.labels import (
    DEFAULT_MODE_OF_PAYMENT,
    LABELS,
    PAYMENT_LABELS,
    PAYMENT_SCHEDULE,
    PAYMENTS,
    SCHEDULE_LABELS,
)
from haflinger_saddle.mapping.sales_invoice.records import (
    Records,
    date_of,
    number_of,
    rows_of,
    signed,
    text_of,
    ticked,
)
from haflinger_saddle.texts import N_

# The payment means codes of a credit transfer, which state the account to pay into (BG-17).
_CREDIT_TRANSFERS = frozenset({"30", "42", "58"})
# The one kind of discount Skonto states.
_PERCENTAGE = "Percentage"


def _skonto(
    records: Records,
    row: Mapping[str, object],
    number: int,
    *,
    issue_date: date | None,
    totals: Totals,
) -> str | None:
    """The line of BT-20 that states the row's discount for early payment, in XRechnung's form
    (REQ-002-PRS-F016); none where the row grants none. Its base amount is the grand total, of
    which ERPNext takes the percentage, where that isn't the amount due."""
    precisions = records["precisions"]
    discount = number_of(row, "discount", precisions, "payment_schedule", term="BT-20", row=number)
    if discount.is_zero():
        return None

    labels = SCHEDULE_LABELS
    kind = text_of(row, "discount_type", term="BT-20", label=labels["discount_type"], row=number)
    if kind != _PERCENTAGE:
        label = labels["discount_type"]
        raise MappingError(
            N_("{0} is {1}: XRechnung states Skonto as a percentage only")
            if kind
            else N_("{0} is empty: XRechnung states Skonto as a percentage only"),
            Text(label),
            Text(kind or ""),
            term="BT-20",
            field=label,
            row=number,
        )
    until = date_of(row, "discount_date", term="BT-20", label=labels["discount_date"], row=number)
    if until is None or issue_date is None:
        label = labels["discount_date"] if until is None else LABELS["posting_date"]
        raise MappingError(
            N_("{0} is empty, so Skonto's days can't be counted"),
            Text(label),
            term="BT-20",
            field=label,
            row=number if until is None else None,
        )
    days = (until - issue_date).days
    if days < 0:
        label = labels["discount_date"]
        raise MappingError(
            N_(
                "{0} is {1}, before the {2} {3}: the Skonto's last day has passed, so enter a "
                "later discount date"
            ),
            Text(label),
            until,
            Text(LABELS["posting_date"]),
            issue_date,
            term="BT-20",
            field=label,
            row=number,
        )
    # Haflinger refuses a value it can't write as given; the refusal names the field.
    try:
        line = skonto_terms(Skonto(days=days, percent=discount))
    except InvoiceWriteError as error:
        label = labels["discount"]
        raise MappingError(
            N_("{0} can't be stated: {1}"),
            Text(label),
            str(error),
            term="BT-20",
            field=label,
            row=number,
        ) from None
    # ERPNext takes the percentage of its grand total, as the e-invoice states it.
    invoice = records["invoice"]
    grand_total = signed(
        number_of(invoice, "grand_total", precisions, "invoice", term="BT-20"),
        ticked(invoice, "is_return", term="BT-3"),
    )
    if grand_total == totals.amount_due:
        return line
    # Of at most two places, it is a base amount Haflinger writes.
    return skonto_terms(Skonto(days=days, percent=discount, base_amount=grand_total))


def payment_terms(records: Records, *, issue_date: date | None, totals: Totals) -> str | None:
    """BT-20: the descriptions of the payment schedule's terms, one per line, then the line of
    its Skonto; none where nothing is due, as ERPNext then grants none. ERPNext takes the
    discount of each row still in time, which XRechnung's form can't state, so a discount on a
    schedule of several rows is refused, before any row's own refusal."""
    rows = list(enumerate(rows_of(records["invoice"], "payment_schedule", PAYMENT_SCHEDULE), 1))
    descriptions = [
        text_of(row, "description", term="BT-20", label=PAYMENT_SCHEDULE, row=number)
        for number, row in rows
    ]
    skontos: list[str | None] = []
    if totals.amount_due is not None and totals.amount_due > 0:
        precisions = records["precisions"]
        granting = any(
            not number_of(
                row, "discount", precisions, "payment_schedule", term="BT-20", row=number
            ).is_zero()
            for number, row in rows
        )
        if granting and len(rows) > 1:
            raise MappingError(
                N_(
                    "{0} grants Skonto on a schedule of several rows, which XRechnung can't "
                    "state as ERPNext takes it: of the grand total for each row still in time"
                ),
                Text(PAYMENT_SCHEDULE),
                term="BT-20",
                field=PAYMENT_SCHEDULE,
            )
        skontos = [
            _skonto(records, row, number, issue_date=issue_date, totals=totals)
            for number, row in rows
        ]
    return "\n".join(line for line in descriptions + skontos if line is not None) or None


class ModeOfPayment(NamedTuple):
    """A mode of payment, with the label of the field it was taken from and the row, which a
    refusal of it names."""

    name: str
    field: str
    row: int | None


def mode_of_payment(
    invoice: Mapping[str, object], precisions: Mapping[str, Mapping[str, int]], default: str | None
) -> ModeOfPayment | None:
    """The mode of payment of the sales invoice's e-invoice (REQ-002-PRS-F014): the one the rows
    of its payment schedule name; with "Include Payment (POS)", where they name none, the one its
    payments rows with an amount name; else `default`, the app's setting; `None` without one. The
    Frappe layer looks up its payment means code for `Records`."""
    label = SCHEDULE_LABELS["mode_of_payment"]
    named = [
        (number, mode)
        for number, row in enumerate(rows_of(invoice, "payment_schedule", PAYMENT_SCHEDULE), 1)
        if (mode := text_of(row, "mode_of_payment", term="BT-81", label=label, row=number))
        is not None
    ]
    if not named and ticked(invoice, "is_pos", term="BT-81"):
        label = PAYMENT_LABELS["mode_of_payment"]
        named = [
            (number, mode)
            for number, row in enumerate(rows_of(invoice, "payments", PAYMENTS), 1)
            if not number_of(
                row, "amount", precisions, "payments", term="BT-81", row=number
            ).is_zero()
            and (mode := text_of(row, "mode_of_payment", term="BT-81", label=label, row=number))
            is not None
        ]
    if not named:
        return None if default is None else ModeOfPayment(default, DEFAULT_MODE_OF_PAYMENT, None)
    (first_row, first), *others = named
    for number, mode in others:
        if mode != first:
            raise MappingError(
                N_("{0} of row {1} is {2}, of row {3} {4}: an e-invoice states one"),
                Text(label),
                number,
                mode,
                first_row,
                first,
                term="BT-81",
                field=label,
                row=number,
            )
    return ModeOfPayment(first, label, first_row)


def payment_instructions(records: Records, is_return: bool) -> PaymentInstructions | None:
    """BG-16: the payment means code; the invoice's name as the payment reference, but not on a
    credit note, which the customer doesn't pay; and for a credit transfer the bank account's
    IBAN and its bank's SWIFT number (BG-17), both without spaces and in capitals, without an
    IBAN none, so that the official rules report the account missing (BR-61). Without a payment
    means, none, as payment instructions need one (BR-49)."""
    means_code = text_of(records, "means_code", term="BT-81", label=N_("Payment means code"))
    if means_code is None:
        return None
    bank = records["bank_account"]
    transfers: tuple[CreditTransfer, ...] = ()
    if means_code in _CREDIT_TRANSFERS and bank is not None:
        iban = compact(
            text_of(bank["account"], "iban", term="BT-84", label=N_("IBAN (Bank Account)"))
        )
        if iban is not None:
            transfers = (
                CreditTransfer(
                    account_id=iban,  # BT-84
                    provider_id=compact(  # BT-86
                        text_of(bank, "swift_number", term="BT-86", label=N_("SWIFT number (Bank)"))
                    ),
                ),
            )
    return PaymentInstructions(
        means_code=means_code,
        # As German practice is, for the customer's bank to match the payment.
        remittance_information=None
        if is_return
        else text_of(records["invoice"], "name", term="BT-83"),
        credit_transfers=transfers,
    )
