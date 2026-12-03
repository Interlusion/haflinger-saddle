"""A sales invoice mapped to Haflinger's model (REQ-002-PRS-F010).

The Frappe layer gathers the sales invoice and the records it reads into `Records`, each
document as `as_dict()` gives it, and with what only ERPNext can look up already looked up: the
codes of the addresses' countries, the contact or the user who submits, the invoice a return is
against. `to_invoice` maps that to an `Invoice`, each term from its stored value or the
derivation REQ-002-PRS-F010 names, and empty where that is empty (REQ-001-PRS-F001); a text of
white space only counts as empty, and every other is taken as stored.
"""

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import TypedDict, cast

from haflinger import Contact, Delivery, Identifier, Invoice, Party, Period, PrecedingInvoice

from haflinger_saddle.mapping.addresses import AddressTerms, address_terms
from haflinger_saddle.mapping.errors import MappingError
from haflinger_saddle.mapping.identifiers import vat_id

# The app's fields on the sales invoice (REQ-002-PRS-F008, REQ-002-PRS-F009).
DELIVERY_DATE = "haflinger_delivery_date"
BUYER_REFERENCE = "haflinger_buyer_reference"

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
# The labels of the fields the mapping reads, as ERPNext's forms show them, which a refusal names
# (REQ-001-PRS-F004); a field of another record than the invoice names its record.
_LABELS = {
    "name": "Name",
    "posting_date": "Posting Date",
    "is_return": "Is Return (Credit Note)",
    "return_against": "Return Against",
    "currency": "Currency",
    "due_date": "Payment Due Date",
    BUYER_REFERENCE: "Buyer reference",
    "po_no": "Customer's Purchase Order",
    "company_tax_id": "Company Tax ID",
    "company_address": "Company Address Name",
    "company_contact_person": "Company Contact Person",
    "customer_name": "Customer Name",
    "tax_id": "Tax Id",
    "customer_address": "Customer Address",
    "contact_email": "Contact Email",
    "shipping_address_name": "Shipping Address Name",
    DELIVERY_DATE: "Delivery date",
    "from_date": "From Date",
    "to_date": "To Date",
}
_PROFILE = "E-invoice profile"
_PAYMENT_SCHEDULE = "Payment Schedule"


class AddressRecord(TypedDict):
    """An Address, as `as_dict()` gives it, with the code of its Country record."""

    address: Mapping[str, object]
    country_code: str | None


class Records(TypedDict):
    """A sales invoice and the records it reads, as the Frappe layer gathers them."""

    invoice: Mapping[str, object]  # the Sales Invoice
    profile: str  # its e-invoice profile, EN 16931 or XRechnung (REQ-002-PRS-F001)
    company: Mapping[str, object]  # the Company
    company_address: AddressRecord | None  # the invoice's Company Address
    customer_address: AddressRecord | None  # its Customer Address
    shipping_address: AddressRecord | None  # its Shipping Address
    company_contact: Mapping[str, object] | None  # its Company Contact Person's Contact
    submitted_by: str | None  # the full name of the user who submits it
    customer: Mapping[str, object]  # the Customer
    returned_invoice: Mapping[str, object] | None  # for a return, the Sales Invoice it's against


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
            f"{label} holds {type(value).__name__}, not text", term=term, field=label, row=row
        )
    return value if value.strip() else None


def _date(
    record: Mapping[str, object], name: str, *, term: str, label: str | None = None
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
    raise MappingError(f"{label} holds no date ({value!r})", term=term, field=label)


def _ticked(record: Mapping[str, object], name: str, *, term: str) -> bool:
    """A check field: 0 or 1, as a number or as text."""
    value = record.get(name)
    if value is None or value == "":
        return False
    if isinstance(value, int) or (isinstance(value, str) and value in {"0", "1"}):
        number = int(value)
        if number in {0, 1}:
            return number == 1
    label = _LABELS[name]
    raise MappingError(f"{label} holds neither 0 nor 1 ({value!r})", term=term, field=label)


def _email(value: str | None) -> Identifier | None:
    return Identifier(value=value, scheme=_EMAIL) if value is not None else None


def _rows(record: Mapping[str, object], name: str, label: str) -> list[Mapping[str, object]]:
    """The rows of a table field, each as `as_dict()` gives it."""
    rows = record.get(name)
    if rows is None:
        return []
    if not isinstance(rows, Sequence):
        raise MappingError(f"{label} holds no rows", field=label)
    table = cast("Sequence[object]", rows)
    if not all(isinstance(row, Mapping) for row in table):
        raise MappingError(f"{label} holds no rows", field=label)
    return cast("list[Mapping[str, object]]", list(table))


def _payment_terms(invoice: Mapping[str, object]) -> str | None:
    """BT-20: the descriptions of the payment schedule's terms, one per line."""
    descriptions = [
        description
        for number, row in enumerate(_rows(invoice, "payment_schedule", _PAYMENT_SCHEDULE), 1)
        if (
            description := _text(
                row, "description", term="BT-20", label=_PAYMENT_SCHEDULE, row=number
            )
        )
        is not None
    ]
    return "\n".join(descriptions) or None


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


def _seller_contact(records: Records) -> Contact | None:
    """BG-6: the invoice's Company Contact Person; where it names none, the user who submits it
    with the company's phone and e-mail."""
    if _text(records["invoice"], "company_contact_person") is not None:
        contact = records["company_contact"]
        if contact is None:
            label = _LABELS["company_contact_person"]
            raise MappingError(f"{label} names no contact", term="BG-6", field=label)
        terms = Contact(
            point=_text(contact, "full_name", term="BT-41", label="Full Name (Contact)"),
            telephone=_text(contact, "phone", term="BT-42", label="Phone (Contact)"),
            email=_text(contact, "email_id", term="BT-43", label="Email Address (Contact)"),
        )
    else:
        company = records["company"]
        terms = Contact(
            point=_text(records, "submitted_by", term="BT-41", label="Full Name (User)"),
            telephone=_text(company, "phone_no", term="BT-42", label="Phone No (Company)"),
            email=_text(company, "email", term="BT-43", label="Email (Company)"),
        )
    return terms if terms != Contact() else None


def _seller(records: Records) -> Party:
    invoice, company = records["invoice"], records["company"]
    tax_id = _text(invoice, "company_tax_id", term="BT-31")
    vat = vat_id(tax_id)
    return Party(
        name=_text(company, "company_name", term="BT-27", label="Company"),
        vat_id=vat,  # BT-31
        tax_registration_id=tax_id if vat is None else None,  # BT-32
        electronic_address=_email(  # BT-34
            _text(company, "email", term="BT-34", label="Email (Company)")
        ),
        contact=_seller_contact(records),  # BG-6
        **_address(invoice, "company_address", records["company_address"]),  # BG-5
    )


def _buyer(records: Records) -> Party:
    invoice = records["invoice"]
    email = _text(invoice, "contact_email", term="BT-49") or _text(
        records["customer"], "email_id", term="BT-49", label="Email Id (Customer)"
    )
    return Party(
        name=_text(invoice, "customer_name", term="BT-44"),
        vat_id=vat_id(_text(invoice, "tax_id", term="BT-48")),
        electronic_address=_email(email),  # BT-49
        **_address(invoice, "customer_address", records["customer_address"]),  # BG-8
    )


def _delivery(records: Records) -> Delivery | None:
    """BT-72, and the shipping address where it isn't the customer address (BG-15)."""
    invoice = records["invoice"]
    shipping = _text(invoice, "shipping_address_name", term="BG-15")
    customer = _text(invoice, "customer_address", term="BG-8")
    delivery = Delivery(
        date=_date(invoice, DELIVERY_DATE, term="BT-72"),
        **_address(
            invoice,
            "shipping_address_name",
            records["shipping_address"] if shipping != customer else None,
        ),
    )
    return delivery if delivery != Delivery() else None


def _invoicing_period(invoice: Mapping[str, object]) -> Period | None:
    """BG-14, where "From Date" and "To Date" are both set."""
    start = _date(invoice, "from_date", term="BT-73")
    end = _date(invoice, "to_date", term="BT-74")
    return Period(start=start, end=end) if start is not None and end is not None else None


def _preceding_invoices(records: Records, is_return: bool) -> tuple[PrecedingInvoice, ...]:
    """BG-3: for a return, the invoice it returns against, with its posting date."""
    if not is_return:
        return ()
    returned = records["returned_invoice"]
    number = _text(records["invoice"], "return_against", term="BT-25")
    issue_date = (
        _date(
            returned,
            "posting_date",
            term="BT-26",
            label=f"Posting Date of {number}" if number else "Posting Date",
        )
        if returned is not None
        else None
    )
    if number is None and issue_date is None:
        return ()
    return (PrecedingInvoice(number=number, issue_date=issue_date),)


def to_invoice(records: Records) -> Invoice:
    """The sales invoice as Haflinger's `Invoice`."""
    invoice, profile = records["invoice"], records["profile"]
    specification = _SPECIFICATIONS.get(profile)
    if specification is None:
        raise MappingError(
            f"The e-invoice profile {profile!r} makes no e-invoice", term="BT-24", field=_PROFILE
        )
    is_return = _ticked(invoice, "is_return", term="BT-3")
    return Invoice(
        number=_text(invoice, "name", term="BT-1"),
        issue_date=_date(invoice, "posting_date", term="BT-2"),
        type_code=_CREDIT_NOTE if is_return else _INVOICE,  # BT-3
        currency_code=_text(invoice, "currency", term="BT-5"),
        due_date=_date(invoice, "due_date", term="BT-9"),
        buyer_reference=_text(invoice, BUYER_REFERENCE, term="BT-10"),
        purchase_order_reference=_text(invoice, "po_no", term="BT-13"),
        payment_terms=_payment_terms(invoice),  # BT-20
        business_process=_XRECHNUNG_PROCESS if profile == "XRechnung" else None,  # BT-23
        specification_id=specification,  # BT-24
        preceding_invoices=_preceding_invoices(records, is_return),  # BG-3
        seller=_seller(records),  # BG-4
        buyer=_buyer(records),  # BG-7
        delivery=_delivery(records),  # BG-13
        invoicing_period=_invoicing_period(invoice),  # BG-14
    )
