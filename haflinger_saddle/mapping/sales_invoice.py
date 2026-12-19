"""A sales invoice mapped to Haflinger's model (REQ-002-PRS-F010).

The Frappe layer gathers the sales invoice and the records it reads into `Records`, each
document as `as_dict()` gives it, and with what only ERPNext can look up already looked up: the
codes of the addresses' countries, the contact or the user who submits, the invoice a return or
a debit note is against, each line's unit code, VAT category and exemption reason, the payment
means code of the mode of payment `mode_of_payment` names, the bank account to pay into, and the
precision of each number field read. `to_invoice` maps that to an `Invoice`, each term from its
stored value or the derivation REQ-002-PRS-F010, REQ-002-PRS-F019, REQ-002-PRS-F020,
REQ-002-PRS-F021 and REQ-002-PRS-F022 name, and empty where that is empty (REQ-001-PRS-F001); a
text of white space only counts as empty, and every other is taken as stored; a number is taken
at its field's precision (REQ-001-PRS-NF001). A return, which ERPNext stores with negative
quantities and amounts, is stated with them positive. What the e-invoice can't state is refused
(REQ-002-PRS-F011).
"""

import json
import re
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from html.parser import HTMLParser
from typing import NamedTuple, TypedDict, cast

from haflinger import (
    AllowanceCharge,
    Contact,
    CreditTransfer,
    Delivery,
    Identifier,
    Invoice,
    InvoiceLine,
    InvoiceWriteError,
    Party,
    PaymentInstructions,
    Period,
    PrecedingInvoice,
    Skonto,
    Totals,
    VatBreakdown,
    skonto_terms,
)

from haflinger_saddle.mapping.addresses import LABELS as ADDRESS_LABELS
from haflinger_saddle.mapping.addresses import AddressTerms, address_terms
from haflinger_saddle.mapping.decimals import from_stored, rounded
from haflinger_saddle.mapping.errors import MappingError, Text
from haflinger_saddle.mapping.identifiers import compact, vat_id
from haflinger_saddle.texts import N_

# The app's fields on the sales invoice (REQ-002-PRS-F001, REQ-002-PRS-F008, REQ-002-PRS-F009).
PROFILE = "haflinger_e_invoice_profile"
DELIVERY_DATE = "haflinger_delivery_date"
BUYER_REFERENCE = "haflinger_buyer_reference"
# The company's tax number, the Steuernummer, a field the app adds (REQ-002-PRS-F017).
TAX_NUMBER = "haflinger_tax_number"

# BT-24 for each e-invoice profile (REQ-002-PRS-F001), as Haflinger writes them.
_SPECIFICATIONS = {
    "EN 16931": "urn:cen.eu:en16931:2017",
    "XRechnung": "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0",
}
# BT-23 for XRechnung, Peppol's billing process.
_XRECHNUNG_PROCESS = "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0"
# BT-3: a commercial invoice, and a credit note for a return.
_INVOICE, _CREDIT_NOTE = "380", "381"
# BT-34 and BT-49 are e-mail addresses.
_EMAIL = "EM"
# BT-98 of the additional discount's allowances: a discount.
_DISCOUNT = "95"
# An intra-community supply, whose deliver-to address is the customer's where no other is named.
_INTRA_COMMUNITY = "K"
# Not subject to VAT: an invoice of such lines alone, stated without VAT identifiers
# (REQ-002-PRS-F017).
_NOT_SUBJECT_TO_VAT = "O"
# The company's fields of REQ-002-PRS-F017, as its form shows them.
_TAX_NUMBER = N_("Tax number (Company)")
_REGISTER_NUMBER = N_("Register Number (Company)")
_CONTACT_NUMBERS = N_("Contact Numbers (Contact)")
# The payment means codes of a credit transfer, which state the account to pay into (BG-17).
_CREDIT_TRANSFERS = frozenset({"30", "42", "58"})
# What ERPNext's item tax rates hold for a tax account that doesn't apply to the line.
_NOT_APPLICABLE = "N/A"
# The one kind of tax row the mapping states, and the one kind of discount Skonto states.
_ON_NET_TOTAL = N_("On Net Total")
_PERCENTAGE = "Percentage"
# The labels of the fields the mapping reads, as ERPNext's forms show them, which a refusal names
# (REQ-001-PRS-F004); a field of another record than the invoice names its record.
_LABELS = {
    "name": N_("Name"),
    "posting_date": N_("Posting Date"),
    "is_return": N_("Is Return (Credit Note)"),
    "return_against": N_("Return Against"),
    # The label ERPNext's form gives "Return Against" on a debit note.
    "adjustment_against": N_("Adjustment Against"),
    "currency": N_("Currency"),
    "due_date": N_("Payment Due Date"),
    BUYER_REFERENCE: N_("Buyer reference"),
    "po_no": N_("Customer's Purchase Order"),
    "customer": N_("Customer"),
    "company_tax_id": N_("Company Tax ID"),
    "company_address": N_("Company Address Name"),
    "company_contact_person": N_("Company Contact Person"),
    "customer_name": N_("Customer Name"),
    "tax_id": N_("Tax Id"),
    "customer_address": N_("Customer Address"),
    "contact_person": N_("Contact Person"),
    "shipping_address_name": N_("Shipping Address Name"),
    DELIVERY_DATE: N_("Delivery date"),
    "from_date": N_("From Date"),
    "to_date": N_("To Date"),
    "net_total": N_("Net Total"),
    "total_taxes_and_charges": N_("Total Taxes and Charges"),
    "taxes_and_charges": N_("Sales Taxes and Charges Template"),
    "grand_total": N_("Grand Total"),
    "rounding_adjustment": N_("Rounding Adjustment"),
    "is_pos": N_("Include Payment (POS)"),
    "paid_amount": N_("Paid Amount"),
    "change_amount": N_("Change Amount"),
    "conversion_rate": N_("Exchange Rate"),
    "party_account_currency": N_("Party Account Currency"),
    "is_debit_note": N_("Is Rate Adjustment Entry (Debit Note)"),
    "is_cash_or_non_trade_discount": N_("Is Cash or Non Trade Discount"),
    "write_off_amount": N_("Write Off Amount"),
    "discount_amount": N_("Additional Discount Amount"),
}
# The labels of the fields of the invoice's items and taxes.
_SALES_ORDER = N_("Sales Order")
_ITEM_LABELS = {
    "idx": N_("No."),
    "qty": N_("Quantity"),
    "rate": N_("Rate"),
    "amount": N_("Amount"),
    "net_amount": N_("Net Amount"),
    "item_name": N_("Item Name"),
    "description": N_("Description"),
    "item_code": N_("Item"),
    "item_tax_rate": N_("Item Tax Rate"),
    "item_tax_template": N_("Item Tax Template"),
}
_TAX_LABELS = {
    "account_head": N_("Account Head"),
    "rate": N_("Tax Rate"),
    "charge_type": N_("Type"),
    "included_in_print_rate": N_("Is this Tax included in Basic Rate?"),
    "base_tax_amount_after_discount_amount": N_(
        "Tax Amount After Discount Amount (Company Currency)"
    ),
}
# The labels of the fields of the invoice's payment schedule and POS payments.
_SCHEDULE_LABELS = {
    "mode_of_payment": N_("Mode of Payment (Payment Schedule)"),
    "discount_type": N_("Discount Type (Payment Schedule)"),
    "discount": N_("Discount (Payment Schedule)"),
    "discount_date": N_("Discount Date (Payment Schedule)"),
}
_PAYMENT_LABELS = {
    "mode_of_payment": N_("Mode of Payment (Sales Invoice Payment)"),
    "amount": N_("Amount (Sales Invoice Payment)"),
}
_ADVANCE_LABELS = {"allocated_amount": N_("Allocated amount (Sales Invoice Advance)")}
_TABLE_LABELS = {
    "invoice": _LABELS,
    "items": _ITEM_LABELS,
    "taxes": _TAX_LABELS,
    "payment_schedule": _SCHEDULE_LABELS,
    "payments": _PAYMENT_LABELS,
    "advances": _ADVANCE_LABELS,
}
_ITEMS, _TAXES = N_("Items"), N_("Sales Taxes and Charges")
_PAYMENTS, _ADVANCES = N_("Sales Invoice Payment"), N_("Sales Invoice Advance")
_ITEM = N_("Sales Invoice Item")
# The app's setting the mode of payment comes from where the invoice names none.
DEFAULT_MODE_OF_PAYMENT = N_("Default mode of payment (Haflinger Saddle Settings)")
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
_AMOUNT_PLACES = 2
_PROFILE = N_("E-invoice profile")
_PAYMENT_SCHEDULE = N_("Payment Schedule")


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


def _text(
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
        label = label or _LABELS[name]
        raise MappingError(
            N_("{0} holds {1}, not text"),
            Text(label),
            type(value).__name__,
            term=term,
            field=label,
            row=row,
        )
    return value if value.strip() else None


def _date(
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
    label = label or _LABELS[name]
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


def _ticked(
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
    label = label or _LABELS[name]
    raise MappingError(
        N_("{0} holds neither 0 nor 1 ({1})"),
        Text(label),
        repr(value),
        term=term,
        field=label,
        row=row,
    )


def _number(
    record: Mapping[str, object],
    name: str,
    precisions: Mapping[str, Mapping[str, int]],
    table: str,
    *,
    term: str,
    row: int | None = None,
) -> Decimal:
    """A number field at its precision; an empty one is zero, as ERPNext keeps it."""
    return _decimal(
        record.get(name),
        precisions[table][name],
        term=term,
        label=_TABLE_LABELS[table][name],
        row=row,
    )


def _decimal(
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


def _email(value: str | None) -> Identifier | None:
    return Identifier(value=value, scheme=_EMAIL) if value is not None else None


def _rows(record: Mapping[str, object], name: str, label: str) -> list[Mapping[str, object]]:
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
    discount = _number(row, "discount", precisions, "payment_schedule", term="BT-20", row=number)
    if discount.is_zero():
        return None

    labels = _SCHEDULE_LABELS
    kind = _text(row, "discount_type", term="BT-20", label=labels["discount_type"], row=number)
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
    until = _date(row, "discount_date", term="BT-20", label=labels["discount_date"], row=number)
    if until is None or issue_date is None:
        label = labels["discount_date"] if until is None else _LABELS["posting_date"]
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
            Text(_LABELS["posting_date"]),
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
    grand_total = _signed(
        _number(invoice, "grand_total", precisions, "invoice", term="BT-20"),
        _ticked(invoice, "is_return", term="BT-3"),
    )
    if grand_total == totals.amount_due:
        return line
    # Of at most two places, it is a base amount Haflinger writes.
    return skonto_terms(Skonto(days=days, percent=discount, base_amount=grand_total))


def _payment_terms(records: Records, *, issue_date: date | None, totals: Totals) -> str | None:
    """BT-20: the descriptions of the payment schedule's terms, one per line, then the line of
    its Skonto; none where nothing is due, as ERPNext then grants none. ERPNext takes the
    discount of each row still in time, which XRechnung's form can't state, so a discount on a
    schedule of several rows is refused, before any row's own refusal."""
    rows = list(enumerate(_rows(records["invoice"], "payment_schedule", _PAYMENT_SCHEDULE), 1))
    descriptions = [
        _text(row, "description", term="BT-20", label=_PAYMENT_SCHEDULE, row=number)
        for number, row in rows
    ]
    skontos: list[str | None] = []
    if totals.amount_due is not None and totals.amount_due > 0:
        precisions = records["precisions"]
        granting = any(
            not _number(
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
                Text(_PAYMENT_SCHEDULE),
                term="BT-20",
                field=_PAYMENT_SCHEDULE,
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
    label = _SCHEDULE_LABELS["mode_of_payment"]
    named = [
        (number, mode)
        for number, row in enumerate(_rows(invoice, "payment_schedule", _PAYMENT_SCHEDULE), 1)
        if (mode := _text(row, "mode_of_payment", term="BT-81", label=label, row=number))
        is not None
    ]
    if not named and _ticked(invoice, "is_pos", term="BT-81"):
        label = _PAYMENT_LABELS["mode_of_payment"]
        named = [
            (number, mode)
            for number, row in enumerate(_rows(invoice, "payments", _PAYMENTS), 1)
            if not _number(
                row, "amount", precisions, "payments", term="BT-81", row=number
            ).is_zero()
            and (mode := _text(row, "mode_of_payment", term="BT-81", label=label, row=number))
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


def _payment_instructions(records: Records, is_return: bool) -> PaymentInstructions | None:
    """BG-16: the payment means code; the invoice's name as the payment reference, but not on a
    credit note, which the customer doesn't pay; and for a credit transfer the bank account's
    IBAN and its bank's SWIFT number (BG-17), both without spaces and in capitals, without an
    IBAN none, so that the official rules report the account missing (BR-61). Without a payment
    means, none, as payment instructions need one (BR-49)."""
    means_code = _text(records, "means_code", term="BT-81", label=N_("Payment means code"))
    if means_code is None:
        return None
    bank = records["bank_account"]
    transfers: tuple[CreditTransfer, ...] = ()
    if means_code in _CREDIT_TRANSFERS and bank is not None:
        iban = compact(
            _text(bank["account"], "iban", term="BT-84", label=N_("IBAN (Bank Account)"))
        )
        if iban is not None:
            transfers = (
                CreditTransfer(
                    account_id=iban,  # BT-84
                    provider_id=compact(  # BT-86
                        _text(bank, "swift_number", term="BT-86", label=N_("SWIFT number (Bank)"))
                    ),
                ),
            )
    return PaymentInstructions(
        means_code=means_code,
        # As German practice is, for the customer's bank to match the payment.
        remittance_information=None
        if is_return
        else _text(records["invoice"], "name", term="BT-83"),
        credit_transfers=transfers,
    )


def _address(
    invoice: Mapping[str, object], name: str, record: AddressRecord | None
) -> AddressTerms:
    """The address the invoice names in the field `name`; none where the field is empty."""
    if _text(invoice, name) is None or record is None:
        return AddressTerms(
            address_line_1=None,
            address_line_2=None,
            city=None,
            post_code=None,
            country_subdivision=None,
            country_code=None,
        )
    return address_terms(record["address"], record["country_code"])


# The company's fields BG-4 and BG-6 fall back to, by their labels.
_COMPANY = N_("Company")
_COMPANY_PHONE = N_("Phone No (Company)")
_COMPANY_EMAIL = N_("Email (Company)")


def _contact_phone(records: Records) -> tuple[str | None, str]:
    """BT-42 of the invoice's Company Contact Person, and the field it comes from: the contact's
    phone, else its mobile number, which Frappe fills only from a number ticked as primary, else
    the first number it lists, else the company's phone, as XRechnung requires one (`BR-DE-6`);
    the contact's phone is named where none is set."""
    contact = records["company_contact"] or {}
    numbers = cast("list[Mapping[str, object]]", contact.get("phone_nos") or [])
    sources = [
        (contact, "phone", N_("Phone (Contact)"), None),
        (contact, "mobile_no", N_("Mobile No (Contact)"), None),
        *((row, "phone", _CONTACT_NUMBERS, number) for number, row in enumerate(numbers, 1)),
        (records["company"], "phone_no", _COMPANY_PHONE, None),
    ]
    for record, name, label, row in sources:
        if (phone := _text(record, name, term="BT-42", label=label, row=row)) is not None:
            return phone, label
    return None, sources[0][2]


def _contact_email(records: Records) -> tuple[str | None, str]:
    """BT-43 of the invoice's Company Contact Person, and the field it comes from: the contact's
    e-mail address, else the company's, as XRechnung requires one (`BR-DE-7`); the contact's is
    named where neither is set."""
    sources = (
        (records["company_contact"] or {}, "email_id", N_("Email Address (Contact)")),
        (records["company"], "email", _COMPANY_EMAIL),
    )
    for record, name, label in sources:
        if (email := _text(record, name, term="BT-43", label=label)) is not None:
            return email, label
    return None, sources[0][2]


def _seller_contact(records: Records) -> Contact | None:
    """BG-6: the invoice's Company Contact Person, with the phone and e-mail address
    `_contact_phone` and `_contact_email` give; where it names none, the user who submits it, or
    the company's name where that is the Administrator, with the company's phone and e-mail."""
    if _text(records["invoice"], "company_contact_person") is not None:
        contact = records["company_contact"]
        if contact is None:
            label = _LABELS["company_contact_person"]
            raise MappingError(N_("{0} names no contact"), Text(label), term="BG-6", field=label)
        terms = Contact(
            point=_text(contact, "full_name", term="BT-41", label=N_("Full Name (Contact)")),
            telephone=_contact_phone(records)[0],
            email=_contact_email(records)[0],
        )
    else:
        company = records["company"]
        record, field, label = _seller_point(records)
        terms = Contact(
            point=_text(record, field, term="BT-41", label=label),
            telephone=_text(company, "phone_no", term="BT-42", label=_COMPANY_PHONE),
            email=_text(company, "email", term="BT-43", label=_COMPANY_EMAIL),
        )
    return terms if terms != Contact() else None


def _seller_point(records: Records) -> tuple[Mapping[str, object], str, str]:
    """Where BT-41 comes from without a Company Contact Person: the record, its field and the
    field's label; the user who submits the invoice, else the company's name, where that is the
    Administrator."""
    if records["submitted_by"] is not None:
        return records, "submitted_by", N_("Full Name (User)")
    return records["company"], "company_name", _COMPANY


def _not_subject_to_vat(records: Records) -> bool:
    """Whether the invoice's lines are not subject to VAT, which they are all or none of
    (REQ-002-PRS-F017)."""
    line_codes = records["line_codes"]
    return bool(line_codes) and all(
        codes["vat_category"] == _NOT_SUBJECT_TO_VAT for codes in line_codes
    )


def _register_number(company: Mapping[str, object]) -> Identifier | None:
    """BT-30: ERPNext Germany's register number of the company, after its register type."""
    number = _text(company, "register_number", term="BT-30", label=_REGISTER_NUMBER)
    if number is None:
        return None
    kind = _text(company, "register_type", term="BT-30", label=N_("Register Type (Company)"))
    # As "HRB 12345", where the number doesn't hold its type already.
    if kind and not number.strip().startswith(kind):
        number = f"{kind} {number}"
    return Identifier(value=number)


def _seller(records: Records) -> Party:
    invoice, company = records["invoice"], records["company"]
    tax_id = _text(invoice, "company_tax_id", term="BT-31")
    vat = vat_id(tax_id)
    tax_number = _text(company, TAX_NUMBER, term="BT-32", label=_TAX_NUMBER)
    if tax_id is not None and vat is None and tax_number not in {None, tax_id.strip()}:
        # Beside the tax number, a Tax ID that isn't a VAT identifier would go unstated.
        label = _LABELS["company_tax_id"]
        raise MappingError(
            N_(
                "{0} holds {1}, which is neither a VAT identifier nor the {2}: an Accounts "
                "Manager enters the VAT identifier as the company's Tax ID, or clears it"
            ),
            Text(label),
            repr(tax_id),
            Text(_TAX_NUMBER),
            term="BT-31",
            field=label,
        )
    return Party(
        name=_text(company, "company_name", term="BT-27", label=_COMPANY),
        legal_registration_id=_register_number(company),  # BT-30
        # BT-31; none on an invoice not subject to VAT (BR-O-02).
        vat_id=None if _not_subject_to_vat(records) else vat,
        tax_registration_id=tax_number or (tax_id if vat is None else None),  # BT-32
        electronic_address=_email(  # BT-34
            _text(company, "email", term="BT-34", label=_COMPANY_EMAIL)
        ),
        identifiers=_supplier_number(records),  # BT-29
        contact=_seller_contact(records),  # BG-6
        **_address(invoice, "company_address", records["company_address"]),  # BG-5
    )


_SUPPLIER_NUMBERS = N_("Supplier Numbers (Customer)")


def _supplier_number(records: Records) -> tuple[Identifier, ...]:
    """BT-29: the company's supplier number at the customer, from the customer's Supplier
    Numbers: the first row of the invoice's company, else the first that names no company, as
    ERPNext doesn't require one."""
    company = records["invoice"].get("company")
    numbers: dict[bool, str] = {}
    for row, values in enumerate(
        _rows(records["customer"], "supplier_numbers", _SUPPLIER_NUMBERS), 1
    ):
        number = _text(values, "supplier_number", term="BT-29", label=_SUPPLIER_NUMBERS, row=row)
        named = values.get("company")
        if number is not None and (named == company or not named):
            numbers.setdefault(bool(named), number)
    number = numbers.get(True, numbers.get(False))
    return () if number is None else (Identifier(value=number),)


def _customer_number(records: Records) -> tuple[Identifier, ...]:
    """BT-46: the customer's ID, where the site names customers by naming series and the ID
    isn't the customer's name; elsewhere an ID that differs from the name, as `Example AG - 1`
    for the second of that name, is no number."""
    invoice = records["invoice"]
    customer = _text(invoice, "customer", term="BT-46")
    if (
        customer is None
        or records["customer_naming"] != "Naming Series"
        or customer == _text(invoice, "customer_name")
    ):
        return ()
    return (Identifier(value=customer),)


def _sales_order(invoice: Mapping[str, object]) -> str | None:
    """BT-14: the sales order the invoice's lines come from, where each line that names one
    names the same."""
    orders = {
        order
        for row, values in enumerate(_rows(invoice, "items", _ITEMS), 1)
        if (order := _text(values, "sales_order", term="BT-14", label=_SALES_ORDER, row=row))
    }
    return orders.pop() if len(orders) == 1 else None


_CONTACT_PERSON_EMAILS = N_("Email IDs (Contact Person)")
_PRIMARY_CONTACT_EMAILS = N_("Email IDs (Customer Primary Contact)")
_CUSTOMER_EMAIL = N_("Email Id (Customer)")
_BILLING_EMAIL = N_("Email Address (Customer Address)")


def _contact_address(contact: Mapping[str, object] | None, label: str, term: str) -> str | None:
    """A contact's e-mail address: its primary address, else the first its Email IDs list, as
    Frappe gives a contact of several addresses, none of them primary, no Email Address."""
    if contact is None:
        return None
    if (email := _text(contact, "email_id", term=term, label=label)) is not None:
        return email
    for row, values in enumerate(_rows(contact, "email_ids", label), 1):
        if (email := _text(values, "email_id", term=term, label=label, row=row)) is not None:
            return email
    return None


def _first_address(value: str | None) -> str | None:
    """The first of the e-mail addresses a field holds: Frappe takes several, separated by commas
    or line breaks, where BT-49 states one."""
    if value is None:
        return None
    return next((part.strip() for part in re.split(r"[,;\n]", value) if part.strip()), None)


def _buyer_email(records: Records) -> tuple[str | None, str]:
    """BT-49 and the field it comes from: the Email Address of the invoice's Customer Address,
    where the customer receives its e-invoices, else the e-mail address of the customer's primary
    contact, read from the contact, as ERPNext doesn't update its copy on the customer when the
    contact changes; the copy is read only where there is no primary contact, so that an address
    removed from the contact isn't stated. The invoice's Contact Person is the buyer's contact
    (BG-9), not where the e-invoice goes. Where none is set, the field that takes one: the
    address's Email Address, or the invoice's Customer Address where it names none
    (REQ-002-PRS-F019)."""
    invoice, customer = records["invoice"], records["customer"]
    billing, primary = records["customer_address"], records["customer_contact"]
    if _text(invoice, "customer_address") is None or billing is None:
        billing = None
    elif email := _first_address(
        _text(billing["address"], "email_id", term="BT-49", label=_BILLING_EMAIL)
    ):
        return email, _BILLING_EMAIL
    if primary is not None:
        email = _contact_address(primary, _PRIMARY_CONTACT_EMAILS, "BT-49")
        if email is not None:
            return email, _PRIMARY_CONTACT_EMAILS
    elif (email := _text(customer, "email_id", term="BT-49", label=_CUSTOMER_EMAIL)) is not None:
        return email, _CUSTOMER_EMAIL
    return None, _BILLING_EMAIL if billing is not None else _LABELS["customer_address"]


_PERSON_NAME = N_("Full Name (Contact Person)")
_PERSON_PHONE = N_("Phone (Contact Person)")
_PERSON_MOBILE = N_("Mobile No (Contact Person)")
_PERSON_NUMBERS = N_("Contact Numbers (Contact Person)")


def _person_phone(contact: Mapping[str, object]) -> tuple[str | None, str]:
    """BT-57 of the invoice's Contact Person, and the field it comes from: its phone, else its
    mobile number, else the first number it lists; its phone is named where none is set."""
    numbers = _rows(contact, "phone_nos", _PERSON_NUMBERS)
    sources = [
        (contact, "phone", _PERSON_PHONE, None),
        (contact, "mobile_no", _PERSON_MOBILE, None),
        *((row, "phone", _PERSON_NUMBERS, number) for number, row in enumerate(numbers, 1)),
    ]
    for record, name, label, row in sources:
        if (phone := _text(record, name, term="BT-57", label=label, row=row)) is not None:
            return phone, label
    return None, _PERSON_PHONE


def _buyer_contact(records: Records) -> Contact | None:
    """BG-9: the invoice's Contact Person, where it names one, with its full name (BT-56), the
    phone `_person_phone` gives (BT-57), and its e-mail address (BT-58) (REQ-002-PRS-F019); a
    Contact Person the site no longer holds gives none, as BG-9 is only whom to ask."""
    contact = records["buyer_contact"]
    if contact is None:
        return None
    terms = Contact(
        point=_text(contact, "full_name", term="BT-56", label=_PERSON_NAME),
        telephone=_person_phone(contact)[0],
        email=_contact_address(contact, _CONTACT_PERSON_EMAILS, "BT-58"),
    )
    return terms if terms != Contact() else None


def _buyer(records: Records) -> Party:
    invoice = records["invoice"]
    email = _buyer_email(records)[0]
    buyer_vat = vat_id(_text(invoice, "tax_id", term="BT-48"))
    return Party(
        name=_text(invoice, "customer_name", term="BT-44"),
        identifiers=_customer_number(records),  # BT-46
        vat_id=None if _not_subject_to_vat(records) else buyer_vat,  # BR-O-02
        electronic_address=_email(email),  # BT-49
        **_address(invoice, "customer_address", records["customer_address"]),  # BG-8
        contact=_buyer_contact(records),  # BG-9
    )


def _delivery(records: Records) -> Delivery | None:
    """BT-72, and the shipping address where it isn't the customer address (BG-15); for an
    intra-community supply without another, the customer address."""
    invoice = records["invoice"]
    deliver_to = _deliver_to(records)
    if deliver_to == "shipping_address_name":
        address = _address(invoice, deliver_to, records["shipping_address"])
    elif deliver_to == "customer_address":
        address = _address(invoice, deliver_to, records["customer_address"])
    else:
        address = _address(invoice, "shipping_address_name", None)
    delivery = Delivery(date=_date(invoice, DELIVERY_DATE, term="BT-72"), **address)
    return delivery if delivery != Delivery() else None


def _deliver_to(records: Records) -> str | None:
    """The invoice's field naming the deliver-to address (BG-15): the shipping address where it
    isn't the customer address; for an intra-community supply without another, the customer
    address; else none."""
    invoice = records["invoice"]
    shipping = _text(invoice, "shipping_address_name", term="BG-15")
    customer = _text(invoice, "customer_address", term="BG-8")
    if shipping is not None and shipping != customer:
        return "shipping_address_name"
    if any(codes["vat_category"] == _INTRA_COMMUNITY for codes in records["line_codes"]):
        return "customer_address"
    return None


def _invoicing_period(records: Records) -> Period | None:
    """BG-14: "From Date" and "To Date" where both are set, else the period of the delivery notes
    the lines come from, where they are of several days."""
    invoice = records["invoice"]
    start = _date(invoice, "from_date", term="BT-73")
    end = _date(invoice, "to_date", term="BT-74")
    if start is not None and end is not None:
        return Period(start=start, end=end)
    if (notes := records["delivery_period"]) is not None:
        return Period(start=notes[0], end=notes[1])
    return None


def _booked_taxes(records: Records, is_return: bool) -> Decimal:
    """BT-111: the invoice's tax rows in the company's currency, as ERPNext books them; without
    rows, zero at the field's places."""
    places = records["precisions"]["taxes"]["base_tax_amount_after_discount_amount"]
    return _signed(
        sum(
            (
                _number(
                    tax,
                    "base_tax_amount_after_discount_amount",
                    records["precisions"],
                    "taxes",
                    term="BT-111",
                    row=number,
                )
                for number, tax in enumerate(_rows(records["invoice"], "taxes", _TAXES), 1)
            ),
            Decimal(0).scaleb(-places),
        ),
        is_return,
    )


def _is_debit_note(invoice: Mapping[str, object]) -> bool:
    """A debit note, which states the amounts it adds to the invoice it adjusts, and goes as an
    invoice naming that invoice (REQ-002-PRS-F010)."""
    return _ticked(invoice, "is_debit_note", term="BT-25")


def _against_label(invoice: Mapping[str, object]) -> str:
    """The label of "Return Against" as the invoice's form shows it."""
    return _LABELS["adjustment_against" if _is_debit_note(invoice) else "return_against"]


def _preceding_invoices(records: Records, adjusts: bool) -> tuple[PrecedingInvoice, ...]:
    """BG-3: for a return or a debit note, the invoice it returns against or adjusts, with its
    posting date."""
    if not adjusts:
        return ()
    returned = records["returned_invoice"]
    invoice = records["invoice"]
    number = _text(invoice, "return_against", term="BT-25", label=_against_label(invoice))
    issue_date = (
        _date(
            returned,
            "posting_date",
            term="BT-26",
            # The posting date of the invoice it returns against or adjusts.
            label=_LABELS["posting_date"],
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
    if _ticked(invoice, "is_cash_or_non_trade_discount", term="BG-20"):
        label = _LABELS["is_cash_or_non_trade_discount"]
        raise MappingError(
            N_("{0} is ticked: the discount changes the grand total apart from the lines"),
            Text(label),
            term="BG-20",
            field=label,
        )
    if _is_debit_note(invoice) and _text(invoice, "return_against") is None:
        label = _LABELS["adjustment_against"]
        raise MappingError(
            N_("{0} is empty: a debit note names the invoice it adjusts"),
            Text(label),
            term="BT-25",
            field=label,
        )
    if not _number(invoice, "write_off_amount", precisions, "invoice", term="BT-115").is_zero():
        label = _LABELS["write_off_amount"]
        raise MappingError(
            N_("{0} is set: the amount due would differ from the totals"),
            Text(label),
            term="BT-115",
            field=label,
        )
    discount = _number(invoice, "discount_amount", precisions, "invoice", term="BT-107")
    if _signed(discount, is_return) < 0:
        label = _LABELS["discount_amount"]
        raise MappingError(
            N_("{0} is negative: a surcharge, which the discount's allowances can't state"),
            Text(label),
            term="BT-107",
            field=label,
        )
    for number, tax in enumerate(_rows(invoice, "taxes", _TAXES), 1):
        label = _TAX_LABELS["charge_type"]
        charge_type = _text(tax, "charge_type", term="BG-23", label=label, row=number)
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
        label = _TAX_LABELS["included_in_print_rate"]
        if _ticked(tax, "included_in_print_rate", term="BT-146", label=label, row=number):
            raise MappingError(
                N_("{0} is ticked: the e-invoice states prices without VAT"),
                Text(label),
                term="BT-146",
                field=label,
                row=number,
            )


class _PlainText(HTMLParser):
    """A Text Editor's HTML as text, as a browser shows it: tags removed, entities decoded, white
    space collapsed, paragraphs and line breaks kept as line breaks, table cells apart, and what
    a browser doesn't show left out."""

    _BREAKS = frozenset(
        {"br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "table"}
    )
    _CELLS = frozenset({"td", "th"})
    _HIDDEN = frozenset({"head", "script", "style", "template"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._HIDDEN:
            self.hidden += 1
        elif tag in self._BREAKS:
            self.parts.append("\n")
        elif tag in self._CELLS:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._HIDDEN:
            self.hidden = max(self.hidden - 1, 0)
        elif tag in self._BREAKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            # A line break in the source is white space, as any other.
            self.parts.append(re.sub(r"\s+", " ", data))


# Text holds markup where one of the tags ERPNext's Text Editor writes, or a comment, starts
# in it; a `<` before anything else, as in `x<y`, is text.
_MARKUP = re.compile(
    r"<(?:/?(?:p|div|br|span|b|strong|i|em|u|s|a|ul|ol|li|table|tr|td|th|h[1-6]|blockquote"
    r"|pre|code|img|sub|sup|font|style|script|head|template)\b|!--)",
    re.IGNORECASE,
)


def _plain_text(description: str | None) -> str | None:
    """BT-154: a description holding markup as the text a browser shows, one line per paragraph
    or line break; one without, as stored."""
    if description is None or not _MARKUP.search(description):
        return description
    parser = _PlainText()
    parser.feed(description)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).split("\n"))
    return "\n".join(line for line in lines if line) or None


class _Line(TypedDict):
    line: InvoiceLine
    amount: Decimal  # BT-131, the line's amount before the additional discount
    net_amount: Decimal  # after it
    codes: LineCodes
    row: int


def _item_tax_rates(item: Mapping[str, object], precision: int, row: int) -> dict[str, Decimal]:
    """The rates of the line's item tax template, by tax account, as ERPNext holds them; a tax
    account that doesn't apply to the line, which ERPNext marks `N/A`, at zero, as ERPNext
    charges no tax of that account on it."""
    label = _ITEM_LABELS["item_tax_rate"]
    text = _text(item, "item_tax_rate", term="BT-152", label=label, row=row)
    try:
        rates: object = json.loads(text) if text is not None else {}
    except ValueError:
        rates = None
    if not isinstance(rates, dict):
        raise MappingError(
            N_("{0} holds no rates ({1})"),
            Text(label),
            repr(text),
            term="BT-152",
            field=label,
            row=row,
        )
    return {
        str(account): (
            Decimal(0).scaleb(-precision)
            if rate == _NOT_APPLICABLE
            else _decimal(rate, precision, term="BT-152", label=label, row=row)
        )
        for account, rate in cast("dict[object, object]", rates).items()
    }


def _line_rate(
    item: Mapping[str, object], taxes: list[Mapping[str, object]], records: Records, row: int
) -> Decimal:
    """BT-152: the sum of the rates of the invoice's tax rows as they apply to the line, those of
    its item tax template in place of the rows' own."""
    precisions = records["precisions"]
    overrides = _item_tax_rates(item, precisions["taxes"]["rate"], row)
    rate = Decimal(0)
    for number, tax in enumerate(taxes, 1):
        account = _text(
            tax, "account_head", term="BT-152", label=_TAX_LABELS["account_head"], row=number
        )
        if account is not None and account in overrides:
            rate += overrides[account]
        else:
            rate += _number(tax, "rate", precisions, "taxes", term="BT-152", row=number)
    return rate


def _signed(value: Decimal, is_return: bool) -> Decimal:
    """The amount as the e-invoice states it: a return's positive; no zero with a sign."""
    value = -value if is_return else value
    return value.copy_abs() if value.is_zero() else value


def _lines(records: Records, is_return: bool) -> list[_Line]:
    """BG-25, with what the VAT breakdown and the allowances need of each line."""
    invoice, precisions = records["invoice"], records["precisions"]
    items = _rows(invoice, "items", _ITEMS)
    taxes = _rows(invoice, "taxes", _TAXES)
    line_codes = records["line_codes"]
    if len(line_codes) != len(items):
        raise MappingError(
            N_("{0} lines' codes were looked up for {1} items"),
            len(line_codes),
            len(items),
            field=_ITEMS,
        )
    categories = [codes["vat_category"] for codes in line_codes]
    if _NOT_SUBJECT_TO_VAT in categories:
        # Not subject to VAT, all lines or none (BR-O-12, BR-O-11).
        for number, category in enumerate(categories, 1):
            if category != categories[0]:
                raise MappingError(
                    N_(
                        "The VAT category of line {0} is {1} and of line 1 {2}: an invoice not "
                        "subject to VAT ({3}) has no line of another category (BR-O-12)"
                    ),
                    number,
                    category,
                    categories[0],
                    _NOT_SUBJECT_TO_VAT,
                    term="BT-151",
                    field=_ITEMS,
                    row=number,
                )
    lines: list[_Line] = []
    for number, (item, codes) in enumerate(zip(items, line_codes, strict=True), 1):

        def amount(
            name: str, term: str, item: Mapping[str, object] = item, row: int = number
        ) -> Decimal:
            return _signed(_number(item, name, precisions, "items", term=term, row=row), is_return)

        net_amount = amount("amount", "BT-131")
        quantity = amount("qty", "BT-129")
        if quantity.is_zero() and not net_amount.is_zero():
            # As ERPNext adjusts a rate on a debit note or a return.
            label = _ITEM_LABELS["qty"]
            raise MappingError(
                N_(
                    "Line {0} has the quantity 0 and the amount {1}, which an e-invoice can't "
                    "state: enter the quantity whose rate it changes"
                ),
                number,
                net_amount,
                term="BT-129",
                field=label,
                row=number,
            )
        price = _number(item, "rate", precisions, "items", term="BT-146", row=number)
        if price < 0:
            # An item price can't be negative (BR-27): the quantity takes the sign.
            price, quantity = -price, _signed(quantity, True)
        lines.append(
            _Line(
                line=InvoiceLine(
                    id=str(number),  # BT-126
                    quantity=quantity,  # BT-129
                    unit_code=codes["unit_code"],  # BT-130
                    net_amount=net_amount,  # BT-131
                    net_price=price,  # BT-146
                    vat_category_code=codes["vat_category"],  # BT-151
                    # BT-152; none where the line is not subject to VAT (BR-O-05).
                    vat_rate=None
                    if codes["vat_category"] == _NOT_SUBJECT_TO_VAT
                    else _line_rate(item, taxes, records, number),
                    item_name=_text(
                        item,
                        "item_name",
                        term="BT-153",
                        label=_ITEM_LABELS["item_name"],
                        row=number,
                    ),
                    item_description=_plain_text(  # BT-154
                        _text(
                            item,
                            "description",
                            term="BT-154",
                            label=_ITEM_LABELS["description"],
                            row=number,
                        )
                    ),
                    seller_item_id=_text(  # BT-155
                        item,
                        "item_code",
                        term="BT-155",
                        label=_ITEM_LABELS["item_code"],
                        row=number,
                    ),
                ),
                amount=net_amount,
                net_amount=amount("net_amount", "BT-116"),
                codes=codes,
                row=number,
            )
        )
    return lines


def _groups(lines: list[_Line]) -> dict[tuple[str | None, Decimal | None], list[_Line]]:
    """The lines by VAT category and rate, in the order they first appear."""
    groups: dict[tuple[str | None, Decimal | None], list[_Line]] = {}
    for line in lines:
        key = (line["line"].vat_category_code, line["line"].vat_rate)
        groups.setdefault(key, []).append(line)
    return groups


def _vat_breakdown(
    records: Records, lines: list[_Line], vat_total: Decimal, is_return: bool
) -> tuple[VatBreakdown, ...]:
    """BG-23, per VAT category and rate: the lines' net amounts, the tax on them at the
    currency's precision, rounded as ERPNext rounds its tax rows, the group with the largest
    taxable amount taking the difference to ERPNext's total taxes, and the exemption reason."""
    groups = _groups(lines)
    taxable = {
        key: sum((line["net_amount"] for line in group), Decimal(0))
        for key, group in groups.items()
    }
    precision = records["precisions"]["invoice"]["total_taxes_and_charges"]
    # The invoice's own text, which its print shows, for a group `_takes_own_reason` names.
    own_reason = _own_exemption_reason(records["invoice"])

    def tax_on(amount: Decimal, rate: Decimal | None) -> Decimal:
        # As ERPNext rounds the tax on the amount it books, which for a return is negative.
        booked = _signed(amount, is_return) * (rate or 0) / 100
        return _signed(rounded(booked, precision, records["rounding"]), is_return)

    if records["round_row_wise"]:
        tax = {
            key: sum((tax_on(line["net_amount"], key[1]) for line in group), Decimal(0))
            for key, group in groups.items()
        }
    else:
        tax = {key: tax_on(amount, key[1]) for key, amount in taxable.items()}
    difference = vat_total - sum(tax.values(), Decimal(0))
    if not difference.is_zero():
        # A group at 0 % states no tax: the largest group with a rate takes the difference.
        rated = [key for key in taxable if key[1] is not None and not key[1].is_zero()]
        if not rated:
            label = _LABELS["total_taxes_and_charges"]
            raise MappingError(
                N_("{0} is {1}, but no line has a VAT rate above zero"),
                Text(label),
                vat_total,
                term="BT-117",
                field=label,
            )
        tax[max(rated, key=lambda key: taxable[key])] += difference
    breakdown: list[VatBreakdown] = []
    for key, group in groups.items():
        reasons = {
            (line["codes"]["exemption_reason_code"], line["codes"]["exemption_reason"])
            for line in group
        }
        if len(reasons) > 1:
            rows = ", ".join(str(line["row"]) for line in group)
            raise MappingError(
                N_(
                    "The lines {0} have the VAT category {1} and rate {2}, but different "
                    "exemption reasons"
                ),
                rows,
                key[0],
                key[1],
                term="BT-121",
                field=_ITEMS,
            )
        ((reason_code, reason),) = reasons
        if own_reason is not None and _takes_own_reason(group):
            reason = own_reason
        breakdown.append(
            VatBreakdown(
                taxable_amount=taxable[key],  # BT-116
                tax_amount=_signed(tax[key], False),  # BT-117
                category_code=key[0],  # BT-118
                # BT-119; 0 where the lines state none, not subject to VAT, as XRechnung
                # requires a rate (BR-DE-14).
                rate=Decimal(0) if key[1] is None else key[1],
                exemption_reason=reason,  # BT-120
                exemption_reason_code=reason_code,  # BT-121
            )
        )
    return tuple(breakdown)


# The invoice's own exemption text, the field ERPNext Germany adds (REQ-002-PRS-F022).
_OWN_REASON = "tax_exemption_reason"
_OWN_REASON_LABEL = "Tax Exemption Reason"  # ERPNext Germany's, translated by it


def _own_exemption_reason(invoice: Mapping[str, object]) -> str | None:
    text = _text(invoice, _OWN_REASON, term="BT-120", label=_OWN_REASON_LABEL)
    return text.strip() if text is not None else None


# The VAT categories whose VAT breakdown states an exemption reason, as EN 16931's rules ask;
# the others forbid one (BR-S-10, BR-Z-10, BR-AF-10, BR-AG-10).
_EXEMPTION_CATEGORIES = frozenset({"E", "AE", "K", "G", "O"})


def _mapped_lines(records: Records) -> list[_Line]:
    """The invoice's lines as `to_invoice` maps them, at its precisions of amounts, which a
    second time leaves as they are."""
    mapped = {**records, "precisions": _amount_precisions(records["precisions"])}
    is_return = _ticked(records["invoice"], "is_return", term="BT-3")
    return _lines(mapped, is_return)  # pyright: ignore[reportArgumentType]


def _takes_own_reason(group: list[_Line]) -> bool:
    """Whether a VAT group states the invoice's own exemption text: its category states an
    exemption reason, and its lines take their category from the invoice's taxes and charges
    template, whose text that field takes, with or without an exemption reason code."""
    return all(
        line["codes"]["vat_category"] in _EXEMPTION_CATEGORIES
        and not line["codes"]["from_item_template"]
        for line in group
    )


def _states_no_reason(group: list[_Line], *, own_reason: bool) -> bool:
    """Whether a VAT group whose category states an exemption reason gets none, neither linked to
    its template nor the invoice's own text (`_vat_breakdown`)."""
    first = group[0]["codes"]
    return (
        first["vat_category"] in _EXEMPTION_CATEGORIES
        and first["exemption_reason_code"] is None
        and first["exemption_reason"] is None
        and not (own_reason and _takes_own_reason(group))
    )


def _allowances(lines: list[_Line]) -> tuple[AllowanceCharge, ...]:
    """BG-20: per VAT category and rate whose lines the additional discount reduced, what it
    took off them."""
    allowances: list[AllowanceCharge] = []
    for (category, rate), group in _groups(lines).items():
        amount = sum((line["amount"] - line["net_amount"] for line in group), Decimal(0))
        if not amount.is_zero():
            allowances.append(
                AllowanceCharge(
                    amount=amount,  # BT-92
                    reason_code=_DISCOUNT,  # BT-98
                    vat_category_code=category,  # BT-95
                    vat_rate=rate,  # BT-96
                )
            )
    return tuple(allowances)


def _unless_zero(value: Decimal) -> Decimal | None:
    return None if value.is_zero() else value


def _prepaid(
    records: Records, is_return: bool, currency: str | None, grand_total_places: int
) -> Decimal:
    """BT-113: the advances allocated, in the invoice's currency, and with "Include Payment
    (POS)" the paid amount less the change. The advances as their rows allocate them, which
    ERPNext books: it sums "Total Advance" before it allocates them as it validates. Advances in
    another currency are converted at the grand total field's places, `grand_total_places`, and
    refused where that leaves more than two."""
    invoice, precisions = records["invoice"], records["precisions"]

    def number(name: str) -> Decimal:
        return _number(invoice, name, precisions, "invoice", term="BT-113")

    advance = sum(
        (
            _number(row, "allocated_amount", precisions, "advances", term="BT-113", row=index)
            for index, row in enumerate(_rows(invoice, "advances", _ADVANCES), 1)
        ),
        Decimal(0),
    )
    account_currency = _text(invoice, "party_account_currency", term="BT-113")
    if account_currency != currency and not advance.is_zero():
        rate = _number(invoice, "conversion_rate", precisions, "invoice", term="BT-113")
        if rate.is_zero():
            label = _LABELS["conversion_rate"]
            raise MappingError(N_("{0} is zero"), Text(label), term="BT-113", field=label)
        converted = (advance / rate).quantize(
            Decimal(1).scaleb(-grand_total_places), rounding=ROUND_HALF_UP
        )
        advance = converted.quantize(Decimal(1).scaleb(-_AMOUNT_PLACES))
        if advance != converted:
            label = _TABLE_LABELS["advances"]["allocated_amount"]
            raise MappingError(
                N_("{0} is {1} {2}, which an e-invoice can't state with {3} decimal places"),
                Text(label),
                converted,
                currency,
                _AMOUNT_PLACES,
                term="BT-113",
                field=label,
            )
    if _ticked(invoice, "is_pos", term="BT-113"):
        advance += number("paid_amount") - number("change_amount")
    return _signed(advance, is_return)


def _totals(
    records: Records,
    is_return: bool,
    lines: list[_Line],
    allowances: tuple[AllowanceCharge, ...],
    *,
    currency: str | None,
    tax_currency: str | None,
    grand_total_places: int,
) -> Totals:
    """BG-22, BT-111 only where the invoice states a tax currency (BT-6); advances in another
    currency converted at `grand_total_places`."""
    invoice, precisions = records["invoice"], records["precisions"]

    def number(name: str, term: str) -> Decimal:
        return _signed(_number(invoice, name, precisions, "invoice", term=term), is_return)

    net_total = number("net_total", "BT-109")
    vat_total = number("total_taxes_and_charges", "BT-110")
    # BT-112 as BR-CO-15 asks: with an additional discount on the grand total, ERPNext keeps the
    # grand total a cent off the net total plus the taxes, which BT-114 then takes.
    total_with_vat = net_total + vat_total
    grand_total = number("grand_total", "BT-115")
    prepaid = _prepaid(records, is_return, currency, grand_total_places)
    rounding = number("rounding_adjustment", "BT-114") + grand_total - total_with_vat
    return Totals(
        line_net_total=sum((line["amount"] for line in lines), Decimal(0)),  # BT-106
        allowance_total=_unless_zero(  # BT-107
            sum((allowance.amount or Decimal(0) for allowance in allowances), Decimal(0))
        ),
        total_without_vat=net_total,
        vat_total=vat_total,
        # BT-111, as ERPNext books the tax rows, which its own total may miss by a cent.
        vat_total_in_tax_currency=_booked_taxes(records, is_return) if tax_currency else None,
        total_with_vat=total_with_vat,  # BT-112
        prepaid_amount=_unless_zero(prepaid),  # BT-113
        rounding_amount=_unless_zero(rounding),  # BT-114
        amount_due=total_with_vat - prepaid + rounding,  # BT-115
    )


def _amount_precisions(
    precisions: Mapping[str, Mapping[str, int]],
) -> dict[str, dict[str, int]]:
    """The precisions, an amount field's at most two places."""
    return {
        table: {
            name: min(precision, _AMOUNT_PLACES) if name in _AMOUNTS.get(table, ()) else precision
            for name, precision in fields.items()
        }
        for table, fields in precisions.items()
    }


def to_invoice(records: Records) -> Invoice:
    """The sales invoice as Haflinger's `Invoice`."""
    invoice, profile = records["invoice"], records["profile"]
    specification = _SPECIFICATIONS.get(profile)
    if specification is None:
        raise MappingError(
            N_("The e-invoice profile {0} makes no e-invoice"),
            repr(profile),
            term="BT-24",
            field=_PROFILE,
        )
    grand_total_places = records["precisions"]["invoice"]["grand_total"]
    # An amount field of more places gives its value with two, or is refused (REQ-002-PRS-F010).
    records = {**records, "precisions": _amount_precisions(records["precisions"])}  # pyright: ignore[reportAssignmentType]
    is_return = _ticked(invoice, "is_return", term="BT-3")
    currency = _text(invoice, "currency", term="BT-5")
    company_currency = _text(
        records["company"], "default_currency", term="BT-6", label=N_("Default Currency (Company)")
    )
    # BT-6: the company's currency, where the invoice is in another.
    tax_currency = company_currency if company_currency not in {None, currency} else None
    _refuse_cases(invoice, records, is_return)
    issue_date = _date(invoice, "posting_date", term="BT-2")
    # As `term_labels` takes them too.
    lines = _mapped_lines(records)
    allowances = _allowances(lines)
    totals = _totals(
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
        number=_text(invoice, "name", term="BT-1"),
        issue_date=issue_date,
        type_code=_CREDIT_NOTE if is_return else _INVOICE,  # BT-3
        currency_code=currency,  # BT-5
        tax_currency_code=tax_currency,  # BT-6
        due_date=_date(invoice, "due_date", term="BT-9"),
        buyer_reference=_text(invoice, BUYER_REFERENCE, term="BT-10"),
        purchase_order_reference=_text(invoice, "po_no", term="BT-13"),
        sales_order_reference=_sales_order(invoice),  # BT-14
        payment_terms=_payment_terms(records, issue_date=issue_date, totals=totals),  # BT-20
        business_process=_XRECHNUNG_PROCESS if profile == "XRechnung" else None,  # BT-23
        specification_id=specification,  # BT-24
        # BG-3, for a return or a debit note.
        preceding_invoices=_preceding_invoices(records, is_return or _is_debit_note(invoice)),
        seller=_seller(records),  # BG-4
        buyer=_buyer(records),  # BG-7
        delivery=_delivery(records),  # BG-13
        invoicing_period=_invoicing_period(records),  # BG-14
        payment_instructions=_payment_instructions(records, is_return),  # BG-16
        allowances=allowances,  # BG-20
        totals=totals,  # BG-22
        vat_breakdown=_vat_breakdown(records, lines, vat_total, is_return),  # BG-23
        lines=tuple(line["line"] for line in lines),  # BG-25
    )


# The terms read from one field of the invoice, by that field (REQ-001-PRS-F004).
_INVOICE_TERMS = {
    "BT-2": "posting_date",
    "BT-3": "is_return",
    "BT-5": "currency",
    "BT-9": "due_date",
    "BT-10": BUYER_REFERENCE,
    "BT-13": "po_no",
    "BT-25": "return_against",
    "BT-31": "company_tax_id",
    "BT-32": "company_tax_id",
    "BT-44": "customer_name",
    "BT-46": "customer",
    "BT-48": "tax_id",
    "BT-72": DELIVERY_DATE,
    "BT-73": "from_date",
    "BT-74": "to_date",
    "BT-109": "net_total",
    "BT-110": "total_taxes_and_charges",
}
# BT-84 and BG-17 where ERPNext proposes no bank account: the customer's, else the company's
# account marked both default and company account (ERPNext's get_default_company_bank_account).
_NO_BANK_ACCOUNT = N_(
    "Company Bank Account (Customer) or Is Default Account and Is Company Account (Bank Account)"
)
# The terms read from one field of another record, by that field's label.
_RECORD_TERMS = {
    "BT-6": N_("Default Currency (Company)"),
    "BT-24": _PROFILE,
    "BT-27": _COMPANY,
    "BT-14": _SALES_ORDER,
    "BT-34": _COMPANY_EMAIL,
    "BT-84": N_("IBAN (Bank Account)"),
    "BT-86": N_("SWIFT number (Bank)"),
}
# The terms of a line read from one of its fields, by that field's label.
_LINE_TERMS = {
    "BT-129": _ITEM_LABELS["qty"],
    "BT-130": N_("UOM"),
    "BT-131": _ITEM_LABELS["amount"],
    "BT-146": _ITEM_LABELS["rate"],
    "BT-153": _ITEM_LABELS["item_name"],
    "BT-154": _ITEM_LABELS["description"],
    "BT-155": _ITEM_LABELS["item_code"],
}
# An address's terms of the seller, the buyer and the deliver-to address, by the Address's field.
_ADDRESS_TERMS = {
    "address_line1": ("BT-35", "BT-50", "BT-75"),
    "address_line2": ("BT-36", "BT-51", "BT-76"),
    "city": ("BT-37", "BT-52", "BT-77"),
    "pincode": ("BT-38", "BT-53", "BT-78"),
    "state": ("BT-39", "BT-54", "BT-79"),
    "country": ("BT-40", "BT-55", "BT-80"),
}


class Target(NamedTuple):
    """The field of a record a message leads to (REQ-002-PRS-F018): a field of a table of the
    invoice with the row, where the message names one."""

    doctype: str
    name: str
    field: str
    row: int | None = None


_SALES_INVOICE = "Sales Invoice"
# The invoice's fields that copy another record's, which ERPNext fetches from it, by the field of
# the invoice naming the record, its doctype and its field: a message on one leads there.
_COPIED = {
    "company_tax_id": ("company", "Company", "tax_id"),
    "tax_id": ("customer", "Customer", "tax_id"),
    "customer_name": ("customer", "Customer", "customer_name"),
}
# The fields of other records the invoice copies, which it takes again only when it is saved.
COPIED_FIELDS = frozenset((doctype, field) for _, doctype, field in _COPIED.values())
# The invoice's tables, whose field a message leads to with its row.
_TABLES = frozenset(table for table in _TABLE_LABELS if table != "invoice")


def _field_targets(
    invoice: Mapping[str, object],
    customer: Mapping[str, object],
    bank: BankAccountRecord | None,
) -> dict[_Label, Target]:
    """The field each label of the mapping names, where the invoice names its record."""
    targets: dict[_Label, Target] = {}

    def add(label: _Label, doctype: str, name: object, field: str) -> None:
        if isinstance(name, str) and name.strip():
            targets[label] = Target(doctype, name, field)

    number = invoice.get("name")
    for field, label in _LABELS.items():
        if field != "name":
            add(
                label,
                _SALES_INVOICE,
                number,
                "return_against" if field == "adjustment_against" else field,
            )
    for field, (link, doctype, source) in _COPIED.items():
        add(_LABELS[field], doctype, invoice.get(link), source)
    for table in _TABLES:
        for label in _TABLE_LABELS[table].values():
            add(label, _SALES_INVOICE, number, table)
    tables = (
        (_ITEMS, "items"),
        (_SALES_ORDER, "items"),
        (_TAXES, "taxes"),
        (_PAYMENT_SCHEDULE, "payment_schedule"),
        (_PAYMENTS, "payments"),
        (_ADVANCES, "advances"),
    )
    for label, table in tables:
        add(label, _SALES_INVOICE, number, table)
    for label in (*_LINE_TERMS.values(), _ITEM_LABELS["item_tax_template"]):
        add((label, _ITEM), _SALES_INVOICE, number, "items")
    # A line's unit, as the refusal of one without a code names it.
    add(_LINE_TERMS["BT-130"], _SALES_INVOICE, number, "items")
    add(_PROFILE, _SALES_INVOICE, number, PROFILE)
    add(_OWN_REASON_LABEL, _SALES_INVOICE, number, _OWN_REASON)
    company = invoice.get("company")
    for label, field in (
        (_COMPANY, "company_name"),
        (_COMPANY_EMAIL, "email"),
        (_COMPANY_PHONE, "phone_no"),
        (_TAX_NUMBER, TAX_NUMBER),
        (_REGISTER_NUMBER, "register_number"),
        (N_("Register Type (Company)"), "register_type"),
        (N_("Default Currency (Company)"), "default_currency"),
    ):
        add(label, "Company", company, field)
    name = invoice.get("customer")
    add(_SUPPLIER_NUMBERS, "Customer", name, "supplier_numbers")
    add(_CUSTOMER_EMAIL, "Customer", name, "email_id")
    person = invoice.get("contact_person")
    add(_CONTACT_PERSON_EMAILS, "Contact", person, "email_ids")
    add(_PERSON_NAME, "Contact", person, "first_name")
    for label in (_PERSON_PHONE, _PERSON_MOBILE, _PERSON_NUMBERS):
        add(label, "Contact", person, "phone_nos")
    add(_BILLING_EMAIL, "Address", invoice.get("customer_address"), "email_id")
    primary = customer.get("customer_primary_contact")
    add(_PRIMARY_CONTACT_EMAILS, "Contact", primary, "email_ids")
    seller = invoice.get("company_contact_person")
    for label, field in (
        (N_("Full Name (Contact)"), "first_name"),
        (N_("Phone (Contact)"), "phone_nos"),
        (N_("Mobile No (Contact)"), "phone_nos"),
        (_CONTACT_NUMBERS, "phone_nos"),
        (N_("Email Address (Contact)"), "email_ids"),
    ):
        add(label, "Contact", seller, field)
    settings = "Haflinger Saddle Settings"
    add(DEFAULT_MODE_OF_PAYMENT, settings, settings, "default_mode_of_payment")
    if bank is not None:
        add(N_("IBAN (Bank Account)"), "Bank Account", bank["account"].get("name"), "iban")
        add(N_("SWIFT number (Bank)"), "Bank", bank["account"].get("bank"), "swift_number")
    for field, label in ADDRESS_LABELS.items():
        for where in ("company_address", "customer_address", "shipping_address_name"):
            add((label, _LABELS[where]), "Address", invoice.get(where), field)
    return targets


def term_targets(records: Records) -> dict[str, Target]:
    """The field each term is read from, as `term_labels` names it, where the invoice names its
    record (REQ-002-PRS-F018); a term read from one of several fields leads to none. As
    `term_labels`, it raises the refusal of an invoice whose lines `to_invoice` refuses."""
    targets = _field_targets(records["invoice"], records["customer"], records["bank_account"])
    labels, either = _term_sources(records)
    return {
        term: targets[label]
        for term, label in labels.items()
        if term not in either and label in targets
    }


def refusal_target(records: Records, error: MappingError) -> Target | None:
    """The field the mapping's refusal names, with its row where it is one of the invoice's
    tables; None where the refusal names no field the invoice's records hold
    (REQ-002-PRS-F018)."""
    return _target(
        _field_targets(records["invoice"], records["customer"], records["bank_account"]), error
    )


def invoice_refusal_target(invoice: Mapping[str, object], error: MappingError) -> Target | None:
    """As `refusal_target`, for a refusal before the records are read, as of a mode of payment
    or a code they look up: the field of the invoice or of its table it names."""
    return _target(_field_targets(invoice, {}, None), error)


def _target(targets: Mapping[_Label, Target], error: MappingError) -> Target | None:
    if error.field is None:
        return None
    target = targets.get(error.field)
    if target is not None and target.doctype == _SALES_INVOICE and target.field in _TABLES:
        return target._replace(row=error.row)
    return target


def term_labels(records: Records, translate: Callable[[str], str] = str) -> dict[str, str]:
    """The label of the field each term is read from, for the invoice `to_invoice` mapped, so
    that a finding Haflinger names the term for can name the field (REQ-001-PRS-F004): an
    address's field by the invoice's field that names the address, a line's without its row. A
    term worked out from several fields, such as a total of the lines, names none; one left empty
    because ERPNext proposes no record, as a bank account, names where ERPNext looks for one. In
    the language `translate` gives, as Frappe's `_` (REQ-001-PRS-NF004). For an invoice
    `to_invoice` maps: its lines are mapped again for their VAT groups, so one it refuses raises
    the refusal here too."""
    labels, either = _term_sources(records)
    translated = {term: _translated(label, translate) for term, label in labels.items()}
    for term, fields in either.items():
        named = [_translated(label, translate) for label in fields]
        translated[term] = named[0]
        for other in named[1:]:
            translated[term] = translate(N_("{0} or {1}")).format(translated[term], other)
    return translated


_Label = str | tuple[str, str]


def _term_sources(records: Records) -> tuple[dict[str, _Label], dict[str, list[_Label]]]:
    """The label of the field each term is read from, as `term_labels` gives it, untranslated;
    and, apart, the terms read from one of several fields, with the label of each."""
    invoice = records["invoice"]
    labels: dict[str, str | tuple[str, str]] = {
        term: _LABELS[name] for term, name in _INVOICE_TERMS.items()
    }
    labels["BT-25"] = _against_label(invoice)
    # BG-14 from the delivery notes names no field of the invoice.
    if _invoicing_period(records) is not None and not (
        invoice.get("from_date") and invoice.get("to_date")
    ):
        labels.pop("BT-73")
        labels.pop("BT-74")
    labels.update(_RECORD_TERMS)
    # Without an account, where ERPNext looks for one, not the IBAN of one that isn't there;
    # BG-17 for XRechnung's rule, which names the group.
    if records["bank_account"] is None:
        labels["BT-84"] = labels["BG-17"] = _NO_BANK_ACCOUNT
    # Where the label is one of several fields, any of which gives the term.
    either: dict[str, list[str | tuple[str, str]]] = {}
    # Without a mode of payment, where `mode_of_payment` looks for one; BG-16 for XRechnung's
    # rule, which names the group (BR-DE-1).
    if records["means_code"] is None:
        either["BG-16"] = either["BT-81"] = _mode_sources(invoice)
    company = records["company"]
    if _text(company, TAX_NUMBER, label=_TAX_NUMBER) is not None:
        labels["BT-32"] = _TAX_NUMBER
    if _text(company, "register_number", label=_REGISTER_NUMBER) is not None:
        labels["BT-30"] = _REGISTER_NUMBER
    # Not for a seller identifier missing, as BR-CO-26's: that is the company's to give.
    if _supplier_number(records):
        labels["BT-29"] = _SUPPLIER_NUMBERS
    # Where a group states the invoice's own exemption text, as `_vat_breakdown` decides it.
    # The lines are mapped again only for an invoice with a line whose category states an
    # exemption reason.
    exempt = any(codes["vat_category"] in _EXEMPTION_CATEGORIES for codes in records["line_codes"])
    groups = list(_groups(_mapped_lines(records)).values()) if exempt else []
    own_reason = _own_exemption_reason(invoice) is not None
    if own_reason and any(_takes_own_reason(group) for group in groups):
        labels["BT-120"] = _OWN_REASON_LABEL
    # Each group that states no exemption reason where its category asks for one: where its
    # reason would come from, as `_vat_breakdown` decides it.
    places = [
        place
        for group in groups
        if _states_no_reason(group, own_reason=own_reason)
        for place in _reason_places(group, invoice)
    ]
    if places:
        either["BT-120"] = either["BT-121"] = list(dict.fromkeys(places))
    labels.update({term: (label, _ITEM) for term, label in _LINE_TERMS.items()})
    # BG-6, as `_seller_contact` reads it.
    if _text(invoice, "company_contact_person") is not None:
        labels.update(
            {
                "BT-41": N_("Full Name (Contact)"),
                "BT-42": _contact_phone(records)[1],
                "BT-43": _contact_email(records)[1],
            }
        )
    else:
        labels.update(
            {
                "BT-41": _seller_point(records)[2],
                "BT-42": _COMPANY_PHONE,
                "BT-43": _COMPANY_EMAIL,
            }
        )
    labels["BT-49"] = _buyer_email(records)[1]
    if (person := records["buyer_contact"]) is not None:
        labels["BT-56"] = _PERSON_NAME
        labels["BT-57"] = _person_phone(person)[1]
        labels["BT-58"] = _CONTACT_PERSON_EMAILS
    # The deliver-to address, as `_delivery` chooses it.
    delivery = _deliver_to(records)
    # An address, and a field of it where the invoice names none: the invoice's field that names
    # one (REQ-002-PRS-F018).
    company_address, customer_address = _LABELS["company_address"], _LABELS["customer_address"]
    labels["BG-5"], labels["BG-8"] = company_address, customer_address
    named = {
        where: _text(invoice, where) is not None and records[where] is not None
        for where in ("company_address", "customer_address")
    }
    for name, (seller, buyer, deliver_to) in _ADDRESS_TERMS.items():
        label = ADDRESS_LABELS[name]
        labels[seller] = (label, company_address) if named["company_address"] else company_address
        labels[buyer] = (label, customer_address) if named["customer_address"] else customer_address
        if delivery is not None:
            labels[deliver_to] = (label, _LABELS[delivery])
    # A line's VAT rate, from its Item Tax Template beside the invoice's tax rows.
    labels["BT-152"] = _ITEM_LABELS["item_tax_template"]
    return labels, either


def _translated(label: str | tuple[str, str], translate: Callable[[str], str]) -> str:
    """A field's label; one of a table or an address, by the field and where it is; without the
    white space some translations put around a label."""
    if isinstance(label, tuple):
        return translate(N_("{0} ({1})")).format(
            translate(label[0]).strip(), translate(label[1]).strip()
        )
    return translate(label).strip()


def _mode_sources(invoice: Mapping[str, object]) -> list[str | tuple[str, str]]:
    """Where `mode_of_payment` finds the invoice's mode of payment: its payments where it is a POS
    invoice, else its payment schedule, which ERPNext clears on a return and an opening invoice
    too (`validate_invoice_documents_schedule`); then the app's setting."""
    sources: list[str | tuple[str, str]] = []
    if invoice.get("is_pos"):
        sources.append(_PAYMENT_LABELS["mode_of_payment"])
    elif not invoice.get("is_return") and invoice.get("is_opening") != "Yes":
        sources.append(_SCHEDULE_LABELS["mode_of_payment"])
    sources.append(DEFAULT_MODE_OF_PAYMENT)
    return sources


def _reason_places(
    group: list[_Line], invoice: Mapping[str, object]
) -> list[str | tuple[str, str]]:
    """Where a VAT group's exemption reason would come from: the template each of its lines takes
    its category from, to which the reason is linked, and the invoice's own text where the group
    would take it (`_takes_own_reason`)."""
    from_item = {line["codes"]["from_item_template"] for line in group}
    places: list[str | tuple[str, str]] = []
    if False in from_item:
        places.append(_LABELS["taxes_and_charges"])
    if True in from_item:
        places.append((_ITEM_LABELS["item_tax_template"], _ITEM))
    if _OWN_REASON in invoice and _takes_own_reason(group):
        places.append(_OWN_REASON_LABEL)
    return places


def check_seller_named(records: Records, invoice: Invoice) -> None:
    """An invoice not subject to VAT, as other apps leave it (REQ-002-PRS-F013), names the
    seller by its tax number, which German law then needs, and by a register number or another
    seller identifier (BR-CO-26), as it states no VAT identifier (REQ-002-PRS-F017)."""
    if not _not_subject_to_vat(records):
        return
    seller = invoice.seller or Party()
    if seller.tax_registration_id is None:
        raise MappingError(
            N_(
                "{0} is empty: an invoice not subject to VAT states no VAT identifier, and German "
                "law then asks for the tax number"
            ),
            Text(_TAX_NUMBER),
            term="BT-32",
            field=_TAX_NUMBER,
        )
    if seller.legal_registration_id is None and not seller.identifiers:
        raise MappingError(
            N_(
                "{0} is empty: an invoice not subject to VAT states no VAT identifier, and names "
                "the company by its register number, ERPNext Germany's, or by a seller "
                "identifier another app adds"
            ),
            Text(_REGISTER_NUMBER),
            term="BT-30",
            field=_REGISTER_NUMBER,
        )
