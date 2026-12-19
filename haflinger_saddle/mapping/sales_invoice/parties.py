"""The seller, the buyer and the delivery of a sales invoice (REQ-002-PRS-F019), and how a
seller not subject to VAT is named (REQ-002-PRS-F017)."""

import re
from collections.abc import Mapping
from typing import cast

from haflinger import Contact, Delivery, Identifier, Invoice, Party

from haflinger_saddle.mapping.addresses import AddressTerms, address_terms
from haflinger_saddle.mapping.errors import MappingError, Text
from haflinger_saddle.mapping.identifiers import vat_id
from haflinger_saddle.mapping.sales_invoice.labels import DELIVERY_DATE, LABELS, TAX_NUMBER
from haflinger_saddle.mapping.sales_invoice.lines import not_subject_to_vat
from haflinger_saddle.mapping.sales_invoice.records import (
    AddressRecord,
    Records,
    date_of,
    rows_of,
    text_of,
)
from haflinger_saddle.texts import N_

# BT-34 and BT-49 are e-mail addresses.
_EMAIL = "EM"
# An intra-community supply, whose deliver-to address is the customer's where no other is named.
_INTRA_COMMUNITY = "K"
# The company's fields of REQ-002-PRS-F017, as its form shows them.
TAX_NUMBER_LABEL = N_("Tax number (Company)")
REGISTER_NUMBER = N_("Register Number (Company)")
CONTACT_NUMBERS = N_("Contact Numbers (Contact)")


def _email(value: str | None) -> Identifier | None:
    return Identifier(value=value, scheme=_EMAIL) if value is not None else None


def _address(
    invoice: Mapping[str, object], name: str, record: AddressRecord | None
) -> AddressTerms:
    """The address the invoice names in the field `name`; none where the field is empty."""
    if text_of(invoice, name) is None or record is None:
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
COMPANY = N_("Company")
COMPANY_PHONE = N_("Phone No (Company)")
COMPANY_EMAIL = N_("Email (Company)")


def contact_phone(records: Records) -> tuple[str | None, str]:
    """BT-42 of the invoice's Company Contact Person, and the field it comes from: the contact's
    phone, else its mobile number, which Frappe fills only from a number ticked as primary, else
    the first number it lists, else the company's phone, as XRechnung requires one (`BR-DE-6`);
    the contact's phone is named where none is set."""
    contact = records["company_contact"] or {}
    numbers = cast("list[Mapping[str, object]]", contact.get("phone_nos") or [])
    sources = [
        (contact, "phone", N_("Phone (Contact)"), None),
        (contact, "mobile_no", N_("Mobile No (Contact)"), None),
        *((row, "phone", CONTACT_NUMBERS, number) for number, row in enumerate(numbers, 1)),
        (records["company"], "phone_no", COMPANY_PHONE, None),
    ]
    for record, name, label, row in sources:
        if (phone := text_of(record, name, term="BT-42", label=label, row=row)) is not None:
            return phone, label
    return None, sources[0][2]


def contact_email(records: Records) -> tuple[str | None, str]:
    """BT-43 of the invoice's Company Contact Person, and the field it comes from: the contact's
    e-mail address, else the company's, as XRechnung requires one (`BR-DE-7`); the contact's is
    named where neither is set."""
    sources = (
        (records["company_contact"] or {}, "email_id", N_("Email Address (Contact)")),
        (records["company"], "email", COMPANY_EMAIL),
    )
    for record, name, label in sources:
        if (email := text_of(record, name, term="BT-43", label=label)) is not None:
            return email, label
    return None, sources[0][2]


def _seller_contact(records: Records) -> Contact | None:
    """BG-6: the invoice's Company Contact Person, with the phone and e-mail address
    `contact_phone` and `contact_email` give; where it names none, the user who submits it, or
    the company's name where that is the Administrator, with the company's phone and e-mail."""
    if text_of(records["invoice"], "company_contact_person") is not None:
        contact = records["company_contact"]
        if contact is None:
            label = LABELS["company_contact_person"]
            raise MappingError(N_("{0} names no contact"), Text(label), term="BG-6", field=label)
        terms = Contact(
            point=text_of(contact, "full_name", term="BT-41", label=N_("Full Name (Contact)")),
            telephone=contact_phone(records)[0],
            email=contact_email(records)[0],
        )
    else:
        company = records["company"]
        record, field, label = seller_point(records)
        terms = Contact(
            point=text_of(record, field, term="BT-41", label=label),
            telephone=text_of(company, "phone_no", term="BT-42", label=COMPANY_PHONE),
            email=text_of(company, "email", term="BT-43", label=COMPANY_EMAIL),
        )
    return terms if terms != Contact() else None


def seller_point(records: Records) -> tuple[Mapping[str, object], str, str]:
    """Where BT-41 comes from without a Company Contact Person: the record, its field and the
    field's label; the user who submits the invoice, else the company's name, where that is the
    Administrator."""
    if records["submitted_by"] is not None:
        return records, "submitted_by", N_("Full Name (User)")
    return records["company"], "company_name", COMPANY


def _register_number(company: Mapping[str, object]) -> Identifier | None:
    """BT-30: ERPNext Germany's register number of the company, after its register type."""
    number = text_of(company, "register_number", term="BT-30", label=REGISTER_NUMBER)
    if number is None:
        return None
    kind = text_of(company, "register_type", term="BT-30", label=N_("Register Type (Company)"))
    # As "HRB 12345", where the number doesn't hold its type already.
    if kind and not number.strip().startswith(kind):
        number = f"{kind} {number}"
    return Identifier(value=number)


def seller_of(records: Records) -> Party:
    invoice, company = records["invoice"], records["company"]
    tax_id = text_of(invoice, "company_tax_id", term="BT-31")
    vat = vat_id(tax_id)
    tax_number = text_of(company, TAX_NUMBER, term="BT-32", label=TAX_NUMBER_LABEL)
    if tax_id is not None and vat is None and tax_number not in {None, tax_id.strip()}:
        # Beside the tax number, a Tax ID that isn't a VAT identifier would go unstated.
        label = LABELS["company_tax_id"]
        raise MappingError(
            N_(
                "{0} holds {1}, which is neither a VAT identifier nor the {2}: an Accounts "
                "Manager enters the VAT identifier as the company's Tax ID, or clears it"
            ),
            Text(label),
            repr(tax_id),
            Text(TAX_NUMBER_LABEL),
            term="BT-31",
            field=label,
        )
    return Party(
        name=text_of(company, "company_name", term="BT-27", label=COMPANY),
        legal_registration_id=_register_number(company),  # BT-30
        # BT-31; none on an invoice not subject to VAT (BR-O-02).
        vat_id=None if not_subject_to_vat(records) else vat,
        tax_registration_id=tax_number or (tax_id if vat is None else None),  # BT-32
        electronic_address=_email(  # BT-34
            text_of(company, "email", term="BT-34", label=COMPANY_EMAIL)
        ),
        identifiers=supplier_number(records),  # BT-29
        contact=_seller_contact(records),  # BG-6
        **_address(invoice, "company_address", records["company_address"]),  # BG-5
    )


SUPPLIER_NUMBERS = N_("Supplier Numbers (Customer)")


def supplier_number(records: Records) -> tuple[Identifier, ...]:
    """BT-29: the company's supplier number at the customer, from the customer's Supplier
    Numbers: the first row of the invoice's company, else the first that names no company, as
    ERPNext doesn't require one."""
    company = records["invoice"].get("company")
    numbers: dict[bool, str] = {}
    for row, values in enumerate(
        rows_of(records["customer"], "supplier_numbers", SUPPLIER_NUMBERS), 1
    ):
        number = text_of(values, "supplier_number", term="BT-29", label=SUPPLIER_NUMBERS, row=row)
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
    customer = text_of(invoice, "customer", term="BT-46")
    if (
        customer is None
        or records["customer_naming"] != "Naming Series"
        or customer == text_of(invoice, "customer_name")
    ):
        return ()
    return (Identifier(value=customer),)


CONTACT_PERSON_EMAILS = N_("Email IDs (Contact Person)")
PRIMARY_CONTACT_EMAILS = N_("Email IDs (Customer Primary Contact)")
CUSTOMER_EMAIL = N_("Email Id (Customer)")
BILLING_EMAIL = N_("Email Address (Customer Address)")


def _contact_address(contact: Mapping[str, object] | None, label: str, term: str) -> str | None:
    """A contact's e-mail address: its primary address, else the first its Email IDs list, as
    Frappe gives a contact of several addresses, none of them primary, no Email Address."""
    if contact is None:
        return None
    if (email := text_of(contact, "email_id", term=term, label=label)) is not None:
        return email
    for row, values in enumerate(rows_of(contact, "email_ids", label), 1):
        if (email := text_of(values, "email_id", term=term, label=label, row=row)) is not None:
            return email
    return None


def _first_address(value: str | None) -> str | None:
    """The first of the e-mail addresses a field holds: Frappe takes several, separated by commas
    or line breaks, where BT-49 states one."""
    if value is None:
        return None
    return next((part.strip() for part in re.split(r"[,;\n]", value) if part.strip()), None)


def buyer_email(records: Records) -> tuple[str | None, str]:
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
    if text_of(invoice, "customer_address") is None or billing is None:
        billing = None
    elif email := _first_address(
        text_of(billing["address"], "email_id", term="BT-49", label=BILLING_EMAIL)
    ):
        return email, BILLING_EMAIL
    if primary is not None:
        email = _contact_address(primary, PRIMARY_CONTACT_EMAILS, "BT-49")
        if email is not None:
            return email, PRIMARY_CONTACT_EMAILS
    elif (email := text_of(customer, "email_id", term="BT-49", label=CUSTOMER_EMAIL)) is not None:
        return email, CUSTOMER_EMAIL
    return None, BILLING_EMAIL if billing is not None else LABELS["customer_address"]


PERSON_NAME = N_("Full Name (Contact Person)")
PERSON_PHONE = N_("Phone (Contact Person)")
PERSON_MOBILE = N_("Mobile No (Contact Person)")
PERSON_NUMBERS = N_("Contact Numbers (Contact Person)")


def person_phone(contact: Mapping[str, object]) -> tuple[str | None, str]:
    """BT-57 of the invoice's Contact Person, and the field it comes from: its phone, else its
    mobile number, else the first number it lists; its phone is named where none is set."""
    numbers = rows_of(contact, "phone_nos", PERSON_NUMBERS)
    sources = [
        (contact, "phone", PERSON_PHONE, None),
        (contact, "mobile_no", PERSON_MOBILE, None),
        *((row, "phone", PERSON_NUMBERS, number) for number, row in enumerate(numbers, 1)),
    ]
    for record, name, label, row in sources:
        if (phone := text_of(record, name, term="BT-57", label=label, row=row)) is not None:
            return phone, label
    return None, PERSON_PHONE


def _buyer_contact(records: Records) -> Contact | None:
    """BG-9: the invoice's Contact Person, where it names one, with its full name (BT-56), the
    phone `person_phone` gives (BT-57), and its e-mail address (BT-58) (REQ-002-PRS-F019); a
    Contact Person the site no longer holds gives none, as BG-9 is only whom to ask."""
    contact = records["buyer_contact"]
    if contact is None:
        return None
    terms = Contact(
        point=text_of(contact, "full_name", term="BT-56", label=PERSON_NAME),
        telephone=person_phone(contact)[0],
        email=_contact_address(contact, CONTACT_PERSON_EMAILS, "BT-58"),
    )
    return terms if terms != Contact() else None


def buyer_of(records: Records) -> Party:
    invoice = records["invoice"]
    email = buyer_email(records)[0]
    buyer_vat = vat_id(text_of(invoice, "tax_id", term="BT-48"))
    return Party(
        name=text_of(invoice, "customer_name", term="BT-44"),
        identifiers=_customer_number(records),  # BT-46
        vat_id=None if not_subject_to_vat(records) else buyer_vat,  # BR-O-02
        electronic_address=_email(email),  # BT-49
        **_address(invoice, "customer_address", records["customer_address"]),  # BG-8
        contact=_buyer_contact(records),  # BG-9
    )


def delivery_of(records: Records) -> Delivery | None:
    """BT-72, and the shipping address where it isn't the customer address (BG-15); for an
    intra-community supply without another, the customer address."""
    invoice = records["invoice"]
    deliver_to = deliver_to_field(records)
    if deliver_to == "shipping_address_name":
        address = _address(invoice, deliver_to, records["shipping_address"])
    elif deliver_to == "customer_address":
        address = _address(invoice, deliver_to, records["customer_address"])
    else:
        address = _address(invoice, "shipping_address_name", None)
    delivery = Delivery(date=date_of(invoice, DELIVERY_DATE, term="BT-72"), **address)
    return delivery if delivery != Delivery() else None


def deliver_to_field(records: Records) -> str | None:
    """The invoice's field naming the deliver-to address (BG-15): the shipping address where it
    isn't the customer address; for an intra-community supply without another, the customer
    address; else none."""
    invoice = records["invoice"]
    shipping = text_of(invoice, "shipping_address_name", term="BG-15")
    customer = text_of(invoice, "customer_address", term="BG-8")
    if shipping is not None and shipping != customer:
        return "shipping_address_name"
    if any(codes["vat_category"] == _INTRA_COMMUNITY for codes in records["line_codes"]):
        return "customer_address"
    return None


def check_seller_named(records: Records, invoice: Invoice) -> None:
    """An invoice not subject to VAT, as other apps leave it (REQ-002-PRS-F013), names the
    seller by its tax number, which German law then needs, and by a register number or another
    seller identifier (BR-CO-26), as it states no VAT identifier (REQ-002-PRS-F017)."""
    if not not_subject_to_vat(records):
        return
    seller = invoice.seller or Party()
    if seller.tax_registration_id is None:
        raise MappingError(
            N_(
                "{0} is empty: an invoice not subject to VAT states no VAT identifier, and German "
                "law then asks for the tax number"
            ),
            Text(TAX_NUMBER_LABEL),
            term="BT-32",
            field=TAX_NUMBER_LABEL,
        )
    if seller.legal_registration_id is None and not seller.identifiers:
        raise MappingError(
            N_(
                "{0} is empty: an invoice not subject to VAT states no VAT identifier, and names "
                "the company by its register number, ERPNext Germany's, or by a seller "
                "identifier another app adds"
            ),
            Text(REGISTER_NUMBER),
            term="BT-30",
            field=REGISTER_NUMBER,
        )
