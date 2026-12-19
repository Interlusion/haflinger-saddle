"""What the mapping of a sales invoice takes, and its values read.

The Frappe layer gathers the sales invoice and the records it reads into `Records`, each
document as `as_dict()` gives it, and with what only ERPNext can look up already looked up: the
codes of the addresses' countries, the contact or the user who submits, the invoice a return or
a debit note is against, each line's unit code, VAT category and exemption reason, the payment
means code of the mode of payment `mode_of_payment` names, the bank account to pay into, and the
precision of each number field read. A text of white space only counts as empty, and every other
is taken as stored (REQ-001-PRS-F001); a number is taken at its field's precision
(REQ-001-PRS-NF001).
"""

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import TypedDict, cast

from haflinger_saddle.mapping.decimals import from_stored
from haflinger_saddle.mapping.errors import MappingError, Text
from haflinger_saddle.mapping.sales_invoice.labels import LABELS, TABLE_LABELS
from haflinger_saddle.texts import N_

# The number fields the mapping reads, by table, whose precisions `Records` holds.
NUMBER_FIELDS = {
    "invoice": (
        "net_total",
        "total_taxes_and_charges",
        "grand_total",
        "rounding_adjustment",
        "paid_amount",
        "change_amount",
        "conversion_rate",
        "write_off_amount",
        "discount_amount",
    ),
    "items": ("qty", "rate", "amount", "net_amount"),
    "taxes": ("rate", "base_tax_amount_after_discount_amount"),
    "payment_schedule": ("discount",),
    "payments": ("amount",),
    "advances": ("allocated_amount",),
}
# The fields of `NUMBER_FIELDS` that give amounts, which an e-invoice states with at most two
# decimal places (CEN's BR-DEC rules); prices, quantities, rates and percentages keep theirs.
_AMOUNTS = {
    "invoice": {
        "net_total",
        "total_taxes_and_charges",
        "grand_total",
        "rounding_adjustment",
        "paid_amount",
        "change_amount",
        "write_off_amount",
        "discount_amount",
    },
    "items": {"amount", "net_amount"},
    "taxes": {"base_tax_amount_after_discount_amount"},
    "payments": {"amount"},
    "advances": {"allocated_amount"},
}
AMOUNT_PLACES = 2


class AddressRecord(TypedDict):
    """An Address, as `as_dict()` gives it, with the code of its Country record."""

    address: Mapping[str, object]
    country_code: str | None


class LineCodes(TypedDict):
    """What only ERPNext can look up for a line: the code of its unit (REQ-001-PRS-F002), its
    VAT category and exemption reason with its name (REQ-001-PRS-F003)."""

    unit_code: str | None
    vat_category: str | None
    exemption_reason_code: str | None
    exemption_reason: str | None
    # Whether these come from the line's item tax template, not the invoice's taxes and charges
    # template.
    from_item_template: bool


class BankAccountRecord(TypedDict):
    """A Bank Account, as `as_dict()` gives it, with the SWIFT number of its Bank."""

    account: Mapping[str, object]
    swift_number: str | None


class Records(TypedDict):
    """A sales invoice and the records it reads, as the Frappe layer gathers them."""

    invoice: Mapping[str, object]  # the Sales Invoice
    profile: str  # its e-invoice profile, EN 16931 or XRechnung (REQ-002-PRS-F001)
    company: Mapping[str, object]  # the Company
    company_address: AddressRecord | None  # the invoice's Company Address
    customer_address: AddressRecord | None  # its Customer Address
    shipping_address: AddressRecord | None  # its Shipping Address
    company_contact: Mapping[str, object] | None  # its Company Contact Person's Contact
    # The full name of the user who submits it; None where that is the Administrator, as when a
    # scheduled job submits.
    submitted_by: str | None
    customer: Mapping[str, object]  # the Customer
    buyer_contact: Mapping[str, object] | None  # the invoice's Contact Person's Contact
    customer_contact: Mapping[str, object] | None  # the customer's Customer Primary Contact's
    customer_naming: str  # how the site names customers: Selling Settings' Customer Naming By
    returned_invoice: Mapping[str, object] | None  # what a return or debit note is against
    line_codes: Sequence[LineCodes]  # for each of the invoice's items, in their order
    # The payment means code linked to the mode of payment `mode_of_payment` names
    # (REQ-001-PRS-F002), and the bank account to pay into (REQ-002-PRS-F020).
    means_code: str | None
    bank_account: BankAccountRecord | None
    # The precision of each field of `NUMBER_FIELDS`, by table, as ERPNext's `precision()` gives
    # it for this invoice.
    precisions: Mapping[str, Mapping[str, int]]
    # How ERPNext rounds each tax row (BT-117): by the site's rounding method, as System Settings
    # names it, and line by line where Accounts Settings' "Round Tax Amount Row-wise" is on.
    rounding: str
    round_row_wise: bool
    # The earliest and latest posting date of the delivery notes the lines come from, where they
    # differ (REQ-002-PRS-F008).
    delivery_period: tuple[date, date] | None


def text_of(
    record: Mapping[str, object],
    name: str,
    *,
    term: str | None = None,
    label: str | None = None,
    row: int | None = None,
) -> str | None:
    """A text field; `label` where it isn't the invoice's field of that name."""
    value = record.get(name)
    if value is None:
        return None
    if not isinstance(value, str):
        label = label or LABELS[name]
        raise MappingError(
            N_("{0} holds {1}, not text"),
            Text(label),
            type(value).__name__,
            term=term,
            field=label,
            row=row,
        )
    return value if value.strip() else None


def date_of(
    record: Mapping[str, object],
    name: str,
    *,
    term: str,
    label: str | None = None,
    row: int | None = None,
) -> date | None:
    """A date field: a date, or text in ISO form, as Frappe has it before and after saving; a
    date and time gives its date."""
    value = record.get(name)
    label = label or LABELS[name]
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise MappingError(
        N_("{0} holds no date ({1})"), Text(label), repr(value), term=term, field=label, row=row
    )


def ticked(
    record: Mapping[str, object],
    name: str,
    *,
    term: str,
    label: str | None = None,
    row: int | None = None,
) -> bool:
    """A check field: 0 or 1, as a number or as text."""
    value = record.get(name)
    if value is None or value == "":
        return False
    if isinstance(value, int) or (isinstance(value, str) and value in {"0", "1"}):
        number = int(value)
        if number in {0, 1}:
            return number == 1
    label = label or LABELS[name]
    raise MappingError(
        N_("{0} holds neither 0 nor 1 ({1})"),
        Text(label),
        repr(value),
        term=term,
        field=label,
        row=row,
    )


def number_of(
    record: Mapping[str, object],
    name: str,
    precisions: Mapping[str, Mapping[str, int]],
    table: str,
    *,
    term: str,
    row: int | None = None,
) -> Decimal:
    """A number field at its precision; an empty one is zero, as ERPNext keeps it."""
    return decimal_of(
        record.get(name),
        precisions[table][name],
        term=term,
        label=TABLE_LABELS[table][name],
        row=row,
    )


def decimal_of(
    value: object, precision: int, *, term: str, label: str, row: int | None = None
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, int | float | str | None):
        raise MappingError(
            N_("{0} holds {1}, not a number"),
            Text(label),
            type(value).__name__,
            term=term,
            field=label,
            row=row,
        )
    try:
        number = from_stored(
            str(value) if isinstance(value, int) else value, precision, term=term, field=label
        )
    except MappingError as error:
        error.row = row
        raise
    return number if number is not None else Decimal(0).scaleb(-precision)


def rows_of(record: Mapping[str, object], name: str, label: str) -> list[Mapping[str, object]]:
    """The rows of a table field, each as `as_dict()` gives it."""
    rows = record.get(name)
    if rows is None:
        return []
    if not isinstance(rows, Sequence) or not all(
        isinstance(row, Mapping) for row in cast("Sequence[object]", rows)
    ):
        raise MappingError(N_("{0} holds no rows"), Text(label), field=label)
    table = cast("Sequence[object]", rows)
    return cast("list[Mapping[str, object]]", list(table))


def is_debit_note(invoice: Mapping[str, object]) -> bool:
    """A debit note, which states the amounts it adds to the invoice it adjusts, and goes as an
    invoice naming that invoice (REQ-002-PRS-F010)."""
    return ticked(invoice, "is_debit_note", term="BT-25")


def against_label(invoice: Mapping[str, object]) -> str:
    """The label of "Return Against" as the invoice's form shows it."""
    return LABELS["adjustment_against" if is_debit_note(invoice) else "return_against"]


def signed(value: Decimal, is_return: bool) -> Decimal:
    """The amount as the e-invoice states it: a return's positive; no zero with a sign."""
    value = -value if is_return else value
    return value.copy_abs() if value.is_zero() else value


def amount_precisions(
    precisions: Mapping[str, Mapping[str, int]],
) -> dict[str, dict[str, int]]:
    """The precisions, an amount field's at most two places."""
    return {
        table: {
            name: min(precision, AMOUNT_PLACES) if name in _AMOUNTS.get(table, ()) else precision
            for name, precision in fields.items()
        }
        for table, fields in precisions.items()
    }
