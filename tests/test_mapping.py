"""The sales invoice mapped (REQ-002-PRS-F010): the header, the parties, the lines, VAT, the
additional discount, the totals and the payment, each term from its stored value or derivation,
and empty where that is empty (REQ-001-PRS-F001); numbers as ERPNext keeps them
(REQ-001-PRS-NF001); the mode of payment (REQ-002-PRS-F014), Skonto (REQ-002-PRS-F016), the
cases refused (REQ-002-PRS-F011), and the tax and register numbers and invoices not subject to
VAT (REQ-002-PRS-F017)."""

import dataclasses
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any, cast

import pytest
from haflinger import (
    TARGET_PROFILES,
    AllowanceCharge,
    Contact,
    CreditTransfer,
    Identifier,
    Invoice,
    PaymentInstructions,
    PrecedingInvoice,
    Skonto,
    read_skonto,
    write_cii,
)

from haflinger_saddle.mapping.errors import MappingError, Text
from haflinger_saddle.mapping.sales_invoice import (
    BUYER_REFERENCE,
    DEFAULT_MODE_OF_PAYMENT,
    DELIVERY_DATE,
    NUMBER_FIELDS,
    PROFILE,
    TAX_NUMBER,
    AddressRecord,
    BankAccountRecord,
    LineCodes,
    ModeOfPayment,
    Records,
    Target,
    check_seller_named,
    invoice_refusal_target,
    mode_of_payment,
    refusal_target,
    term_labels,
    term_targets,
    to_invoice,
)

EN16931 = "urn:cen.eu:en16931:2017"
XRECHNUNG = "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0"
PEPPOL_BILLING = "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0"

COMPANY_ADDRESS = {
    "address_line1": "Musterstraße 1",
    "city": "Berlin",
    "pincode": "10115",
    "country": "Germany",
}
CUSTOMER_ADDRESS = {
    "address_line1": "Beispielweg 2",
    "city": "Wien",
    "pincode": "1010",
    "country": "Austria",
}
SHIPPING_ADDRESS = {
    "address_line1": "Lagerstraße 3",
    "city": "Graz",
    "pincode": "8010",
    "country": "Austria",
}


def address(values: Mapping[str, object], country_code: str) -> AddressRecord:
    return AddressRecord(address=values, country_code=country_code)


VAT_19 = "1776 - Umsatzsteuer 19 % - EX"
VAT_7 = "1771 - Umsatzsteuer 7 % - EX"
# The precisions of the fields read, as ERPNext's `precision()` gives them: currency fields of
# two places, floats of three, the exchange rate of nine.
PRECISIONS = {
    "invoice": {
        "net_total": 2,
        "total_taxes_and_charges": 2,
        "grand_total": 2,
        "rounding_adjustment": 2,
        "paid_amount": 2,
        "change_amount": 2,
        "conversion_rate": 9,
        "write_off_amount": 2,
        "discount_amount": 2,
    },
    "items": {"qty": 3, "rate": 2, "amount": 2, "net_amount": 2},
    "taxes": {"rate": 3, "base_tax_amount_after_discount_amount": 2},
    "payment_schedule": {"discount": 3},
    "payments": {"amount": 2},
    "advances": {"allocated_amount": 2},
}
# A made-up IBAN with right check digits, and a made-up BIC.
IBAN = "DE79 0000 0000 1234 5678 90"
BIC = "EXAMDEFFXXX"
# The invoice's name in `records`.
NUMBER = "ACC-SINV-2026-00001"


def line(number: int, **changes: object) -> dict[str, object]:
    """A row of the invoice's items, as `as_dict()` gives it: numbers as floats."""
    values: dict[str, object] = {
        "idx": number,
        "item_code": "Consulting",
        "item_name": "Beratung",
        "description": "<p>Beratung vor Ort</p>",
        "qty": 2.0,
        "uom": "Nos",
        "rate": 50.0,
        "amount": 100.0,
        "net_amount": 100.0,
        "item_tax_template": None,
        "item_tax_rate": "{}",
    }
    values.update(changes)
    return values


def codes(
    category: str = "S", unit: str = "C62", *, item_template: bool = False, **reason: str
) -> LineCodes:
    """What the Frappe layer looks up for a line (REQ-001-PRS-F002, REQ-001-PRS-F003), from the
    invoice's taxes and charges template, or from the line's item tax template."""
    return LineCodes(
        unit_code=unit,
        vat_category=category,
        exemption_reason_code=reason.get("code"),
        exemption_reason=reason.get("text"),
        from_item_template=item_template,
    )


def tax(account: str, rate: float, amount: float, base: float | None = None) -> dict[str, object]:
    """A tax row of `amount`, `base` in the company's currency, as ERPNext books it."""
    return {
        "charge_type": "On Net Total",
        "account_head": account,
        "rate": rate,
        "tax_amount": amount,
        "base_tax_amount_after_discount_amount": amount if base is None else base,
    }


def records(**changes: Any) -> Records:
    """A sales invoice and the records it reads, as the Frappe layer hands them over: each
    document as `as_dict()` gives it. `invoice` in `changes` changes the invoice's fields."""
    invoice: dict[str, object] = {
        "name": NUMBER,
        "posting_date": date(2026, 11, 28),
        "is_return": 0,
        "return_against": None,
        "currency": "EUR",
        "due_date": date(2026, 12, 28),
        "payment_schedule": [{"description": "Zahlbar innerhalb von 30 Tagen"}],
        BUYER_REFERENCE: "04011000-12345-67",
        "po_no": "PO-4711",
        "company_tax_id": "DE 123 456 789",
        "customer_name": "Example AG",
        "tax_id": "ATU12345678",
        "company_address": "Example GmbH-Billing",
        "customer_address": "Example AG-Billing",
        "shipping_address_name": "Example AG-Billing",
        "company_contact_person": "Erika Mustermann-Example GmbH",
        "contact_email": "einkauf@example.com",
        DELIVERY_DATE: date(2026, 11, 25),
        "from_date": None,
        "to_date": None,
        # Two lines at 19 %: 2 at 50.00 and 1.5 hours at 80.00.
        "items": [
            line(1),
            line(
                2,
                item_code="Repair",
                item_name="Reparatur",
                description="Reparatur",
                qty=1.5,
                uom="Hour",
                rate=80.0,
                amount=120.0,
                net_amount=120.0,
            ),
        ],
        "taxes": [tax(VAT_19, 19.0, 41.8)],
        "net_total": 220.0,
        "total_taxes_and_charges": 41.8,
        "base_total_taxes_and_charges": 41.8,
        "grand_total": 261.8,
        "rounding_adjustment": 0.0,
        "total_advance": 0.0,
        "is_pos": 0,
        "paid_amount": 0.0,
        "change_amount": 0.0,
        "conversion_rate": 1.0,
        "party_account_currency": "EUR",
        "is_debit_note": 0,
        "is_cash_or_non_trade_discount": 0,
        "write_off_amount": 0.0,
        "discount_amount": 0.0,
    }
    invoice.update(changes.pop("invoice", {}))
    values: dict[str, Any] = {
        "invoice": invoice,
        "profile": "EN 16931",
        "company": {
            "company_name": "Example GmbH",
            "email": "rechnung@example.com",
            "phone_no": "+49 30 1234567",
            "default_currency": "EUR",
        },
        "company_address": address(COMPANY_ADDRESS, "de"),
        "customer_address": address(CUSTOMER_ADDRESS, "at"),
        "shipping_address": address(CUSTOMER_ADDRESS, "at"),
        "company_contact": {
            "full_name": "Erika Mustermann",
            "phone": "+49 30 7654321",
            "email_id": "erika.mustermann@example.com",
        },
        "submitted_by": "Max Mustermann",
        "customer": {"email_id": "info@example.com"},
        # The Contacts of the invoice's Contact Person and of the customer's primary contact.
        "buyer_contact": None,
        "customer_contact": None,
        # Selling Settings' Customer Naming By, ERPNext's default.
        "customer_naming": "Customer Name",
        "returned_invoice": None,
        "line_codes": [codes(), codes(unit="HUR")],
        # SEPA credit transfer, into the company's account.
        "means_code": "58",
        "bank_account": BankAccountRecord(account={"iban": IBAN}, swift_number=BIC),
        "precisions": PRECISIONS,
        # ERPNext's tax rows rounded by the site's rounding method, here commercial rounding, and
        # not line by line.
        "rounding": "Commercial Rounding",
        "round_row_wise": False,
        # The earliest and latest posting date of the delivery notes the lines come from, where
        # they differ.
        "delivery_period": None,
    }
    values.update(changes)
    return Records(**values)


def test_the_profiles_are_haflingers() -> None:
    # Haflinger writes EXTENDED too since 0.7; the app offers these two (REQ-002-PRS-F001).
    assert {EN16931, XRECHNUNG} <= set(TARGET_PROFILES)


def test_the_precisions_cover_the_number_fields() -> None:
    assert {table: set(fields) for table, fields in NUMBER_FIELDS.items()} == {
        table: set(fields) for table, fields in PRECISIONS.items()
    }


# The invoice


def test_the_invoice_gives_its_number_date_type_and_currency() -> None:
    invoice = to_invoice(records())
    assert invoice.number == "ACC-SINV-2026-00001"  # BT-1
    assert invoice.issue_date == date(2026, 11, 28)  # BT-2
    assert invoice.type_code == "380"  # BT-3
    assert invoice.currency_code == "EUR"  # BT-5
    assert invoice.preceding_invoices == ()  # BG-3


def test_a_date_stored_as_text_gives_the_date() -> None:
    invoice = to_invoice(records(invoice={"posting_date": "2026-11-28"}))
    assert invoice.issue_date == date(2026, 11, 28)


def test_a_date_that_isnt_one_is_refused_naming_its_field() -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(records(invoice={"posting_date": "28.11.2026"}))
    assert (refused.value.term, refused.value.field) == ("BT-2", "Posting Date")


def test_a_date_and_time_gives_its_date() -> None:
    invoice = to_invoice(records(invoice={"posting_date": datetime(2026, 11, 28, 10, 30)}))
    assert invoice.issue_date == date(2026, 11, 28)
    assert type(invoice.issue_date) is date


def test_a_date_of_white_space_only_is_empty() -> None:
    assert to_invoice(records(invoice={"due_date": " "})).due_date is None  # BT-9


def test_a_value_that_isnt_text_is_refused_naming_its_field_and_term() -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(records(invoice={"company_tax_id": 123}))
    assert (refused.value.term, refused.value.field) == ("BT-31", "Company Tax ID")


def test_a_payment_term_that_isnt_text_is_refused_naming_its_row() -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(
            records(invoice={"payment_schedule": [{"description": "30 Tage"}, {"description": 5}]})
        )
    assert (refused.value.term, refused.value.field, refused.value.row) == (
        "BT-20",
        "Payment Schedule",
        2,
    )


@pytest.mark.parametrize("schedule", ["30 Tage", 5])
def test_a_table_that_isnt_one_is_refused(schedule: object) -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(records(invoice={"payment_schedule": schedule}))
    assert refused.value.field == "Payment Schedule"


def test_a_number_in_a_date_field_is_refused() -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(records(invoice={"due_date": 20261228}))
    assert (refused.value.term, refused.value.field) == ("BT-9", "Payment Due Date")


def test_a_return_gives_a_credit_note_naming_the_invoice_it_returns_against() -> None:
    invoice = to_invoice(
        records(
            invoice={"is_return": 1, "return_against": "ACC-SINV-2026-00000"},
            returned_invoice={"posting_date": date(2026, 10, 30)},
        )
    )
    assert invoice.type_code == "381"  # BT-3
    assert invoice.preceding_invoices == (  # BT-25, BT-26
        PrecedingInvoice(number="ACC-SINV-2026-00000", issue_date=date(2026, 10, 30)),
    )


def test_a_debit_note_gives_an_invoice_naming_the_invoice_it_adjusts() -> None:
    invoice = to_invoice(
        records(
            invoice={"is_debit_note": 1, "return_against": "ACC-SINV-2026-00000"},
            returned_invoice={"posting_date": date(2026, 10, 30)},
        )
    )
    assert invoice.type_code == "380"  # BT-3
    assert invoice.preceding_invoices == (  # BT-25, BT-26
        PrecedingInvoice(number="ACC-SINV-2026-00000", issue_date=date(2026, 10, 30)),
    )


def test_is_debit_note_that_is_neither_0_nor_1_is_refused_naming_the_reference() -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(records(invoice={"is_debit_note": 2, "return_against": "ACC-SINV-2026-00000"}))
    assert (refused.value.term, refused.value.field) == (
        "BT-25",
        "Is Rate Adjustment Entry (Debit Note)",
    )


def test_a_debit_notes_reference_is_named_as_its_form_names_it() -> None:
    debit_note = records(
        invoice={"is_debit_note": 1, "return_against": "ACC-SINV-2026-00000"},
        returned_invoice={"posting_date": date(2026, 10, 30)},
    )
    assert term_labels(debit_note)["BT-25"] == "Adjustment Against"
    assert term_labels(records())["BT-25"] == "Return Against"


def test_is_return_stored_as_text_is_read_as_its_number() -> None:
    assert to_invoice(records(invoice={"is_return": "0"})).type_code == "380"
    assert to_invoice(records(invoice={"is_return": "1"})).type_code == "381"


def test_is_return_empty_is_no_return() -> None:
    invoice = to_invoice(records(invoice={"is_return": "", "payment_schedule": None}))
    assert invoice.type_code == "380"
    assert invoice.payment_terms is None


@pytest.mark.parametrize("value", ["yes", 2])
def test_is_return_that_is_neither_0_nor_1_is_refused(value: object) -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(records(invoice={"is_return": value}))
    assert (refused.value.term, refused.value.field) == ("BT-3", "Is Return (Credit Note)")


def test_a_return_without_return_against_names_no_invoice() -> None:
    invoice = to_invoice(records(invoice={"is_return": 1}))
    assert invoice.type_code == "381"
    assert invoice.preceding_invoices == ()


def test_a_returned_invoice_without_a_date_is_refused_naming_its_date() -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(
            records(
                invoice={"is_return": 1, "return_against": "ACC-SINV-2026-00000"},
                returned_invoice={"posting_date": "bad"},
            )
        )
    # The posting date of the invoice it returns against, a field ERPNext translates.
    assert (refused.value.term, refused.value.field) == ("BT-26", "Posting Date")


def test_the_due_date_and_payment_terms() -> None:
    invoice = to_invoice(
        records(
            invoice={
                "payment_schedule": [
                    {"description": "Anzahlung bei Auftrag"},
                    {"description": ""},
                    {"description": "Rest innerhalb von 30 Tagen"},
                ]
            }
        )
    )
    assert invoice.due_date == date(2026, 12, 28)  # BT-9
    # BT-20: the descriptions of the schedule's terms, one per line.
    assert invoice.payment_terms == "Anzahlung bei Auftrag\nRest innerhalb von 30 Tagen"


def test_the_buyer_reference_and_purchase_order() -> None:
    invoice = to_invoice(records())
    assert invoice.buyer_reference == "04011000-12345-67"  # BT-10
    assert invoice.purchase_order_reference == "PO-4711"  # BT-13


def test_en_16931_names_its_profile_and_no_business_process() -> None:
    invoice = to_invoice(records(profile="EN 16931"))
    assert invoice.specification_id == EN16931  # BT-24
    assert invoice.business_process is None  # BT-23


def test_xrechnung_names_its_profile_and_peppols_business_process() -> None:
    invoice = to_invoice(records(profile="XRechnung"))
    assert invoice.specification_id == XRECHNUNG  # BT-24
    assert invoice.business_process == PEPPOL_BILLING  # BT-23


def test_a_profile_without_an_e_invoice_is_refused() -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(records(profile="None"))
    assert (refused.value.term, refused.value.field) == ("BT-24", "E-invoice profile")


# The seller


def test_the_company_is_the_seller() -> None:
    seller = to_invoice(records()).seller
    assert seller is not None
    assert seller.name == "Example GmbH"  # BT-27
    assert seller.vat_id == "DE123456789"  # BT-31, compacted
    assert seller.tax_registration_id is None  # BT-32
    assert (seller.address_line_1, seller.city, seller.post_code, seller.country_code) == (
        "Musterstraße 1",
        "Berlin",
        "10115",
        "DE",
    )  # BG-5
    assert seller.electronic_address == Identifier(value="rechnung@example.com", scheme="EM")


def test_a_company_tax_id_that_isnt_a_vat_identifier_is_its_tax_number() -> None:
    seller = to_invoice(records(invoice={"company_tax_id": "12/345/67890"})).seller
    assert seller is not None
    assert seller.vat_id is None  # BT-31
    assert seller.tax_registration_id == "12/345/67890"  # BT-32, as stored


def test_the_company_contact_person_is_the_sellers_contact() -> None:
    seller = to_invoice(records()).seller
    assert seller is not None
    assert seller.contact == Contact(  # BG-6
        point="Erika Mustermann",  # BT-41
        telephone="+49 30 7654321",  # BT-42
        email="erika.mustermann@example.com",  # BT-43
    )


def test_a_contact_person_without_a_phone_gives_their_mobile_number() -> None:
    # XRechnung requires the seller contact's phone (BR-DE-6).
    contact = {"full_name": "Erika Mustermann", "phone": None, "mobile_no": "+49 170 1234567"}
    changed = records(company_contact=contact)
    seller = to_invoice(changed).seller
    assert seller is not None
    assert seller.contact is not None
    assert seller.contact.telephone == "+49 170 1234567"  # BT-42
    assert term_labels(changed)["BT-42"] == "Mobile No (Contact)"


def test_a_contact_person_without_a_primary_number_gives_the_first_listed() -> None:
    # Frappe fills phone and mobile number only from a number ticked as primary.
    numbers = [{"phone": " "}, {"phone": "+49 170 7654321"}, {"phone": "+49 170 1111111"}]
    contact = {"full_name": "Erika Mustermann", "phone": None, "phone_nos": numbers}
    changed = records(company_contact=contact)
    seller = to_invoice(changed).seller
    assert seller is not None
    assert seller.contact is not None
    assert seller.contact.telephone == "+49 170 7654321"  # BT-42
    assert term_labels(changed)["BT-42"] == "Contact Numbers (Contact)"


def test_a_contact_person_without_any_phone_gives_the_companys() -> None:
    contact: dict[str, object] = {
        "full_name": "Erika Mustermann",
        "phone": "",
        "mobile_no": None,
        "phone_nos": [],
    }
    changed = records(company_contact=contact)
    seller = to_invoice(changed).seller
    assert seller is not None
    assert seller.contact is not None
    assert seller.contact.telephone == "+49 30 1234567"  # BT-42
    assert term_labels(changed)["BT-42"] == "Phone No (Company)"


def test_a_contact_person_without_an_e_mail_address_gives_the_companys() -> None:
    # XRechnung requires the seller contact's e-mail address (BR-DE-7).
    contact = {"full_name": "Erika Mustermann", "phone": "+49 30 7654321", "email_id": None}
    changed = records(company_contact=contact)
    seller = to_invoice(changed).seller
    assert seller is not None
    assert seller.contact is not None
    assert seller.contact.email == "rechnung@example.com"  # BT-43
    assert term_labels(changed)["BT-43"] == "Email (Company)"


def test_where_no_phone_is_set_the_contacts_phone_is_named() -> None:
    contact = {"full_name": "Erika Mustermann", "phone": None, "mobile_no": None}
    changed = records(company_contact=contact, company=COMPANY | {"phone_no": None})
    seller = to_invoice(changed).seller
    assert seller is not None
    assert seller.contact is not None
    assert seller.contact.telephone is None
    assert term_labels(changed)["BT-42"] == "Phone (Contact)"


def test_without_a_contact_person_the_submitting_user_is_the_sellers_contact() -> None:
    # The contact handed over doesn't count where the invoice names none.
    seller = to_invoice(records(invoice={"company_contact_person": None})).seller
    assert seller is not None
    assert seller.contact == Contact(
        point="Max Mustermann", telephone="+49 30 1234567", email="rechnung@example.com"
    )


def test_where_the_administrator_submits_the_companys_name_is_the_sellers_contact() -> None:
    # As a scheduled job, such as Auto Repeat's, submits: the Frappe layer hands over no user.
    seller = to_invoice(records(invoice={"company_contact_person": None}, submitted_by=None)).seller
    assert seller is not None
    assert seller.contact == Contact(
        point="Example GmbH", telephone="+49 30 1234567", email="rechnung@example.com"
    )


def test_a_contact_person_without_their_contact_is_refused() -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(records(company_contact=None))
    assert (refused.value.term, refused.value.field) == ("BG-6", "Company Contact Person")


def test_an_address_the_invoice_doesnt_name_isnt_taken() -> None:
    invoice = to_invoice(records(invoice={"company_address": None, "customer_address": None}))
    assert invoice.seller is not None
    assert invoice.buyer is not None
    assert invoice.seller.address_line_1 is None  # BG-5
    assert invoice.buyer.address_line_1 is None  # BG-8


# The buyer


def test_the_customer_is_the_buyer() -> None:
    buyer = to_invoice(records()).buyer
    assert buyer is not None
    assert buyer.name == "Example AG"  # BT-44
    assert buyer.vat_id == "ATU12345678"  # BT-48
    assert (buyer.address_line_1, buyer.city, buyer.post_code, buyer.country_code) == (
        "Beispielweg 2",
        "Wien",
        "1010",
        "AT",
    )  # BG-8
    # BT-49: the customer's, as its address holds none.
    assert buyer.electronic_address == Identifier(value="info@example.com", scheme="EM")


def test_a_customer_tax_id_that_isnt_a_vat_identifier_gives_no_vat_identifier() -> None:
    buyer = to_invoice(records(invoice={"tax_id": "12/345/67890"})).buyer
    assert buyer is not None
    assert buyer.vat_id is None  # BT-48


def billed_to(email: str | None) -> AddressRecord:
    """The customer address of `records`, with `email` as its Email Address."""
    return address({**CUSTOMER_ADDRESS, "email_id": email}, "at")


def test_the_buyers_electronic_address_is_the_billing_addresss_before_the_contacts() -> None:
    def bt_49(**changes: object) -> str | None:
        buyer = to_invoice(records(**changes)).buyer
        assert buyer is not None
        return buyer.electronic_address.value if buyer.electronic_address else None

    person = {"email_id": "buchhaltung@example.com"}
    primary = {"email_id": "zentrale@example.com"}
    billing = billed_to("eingang@example.com")
    # The billing address's, also beside a contact person and a primary contact with another.
    assert bt_49(customer_address=billing, buyer_contact=person, customer_contact=primary) == (
        "eingang@example.com"
    )
    # The first of several, which Frappe's field takes.
    several = billed_to(" eingang@example.com, buchhaltung@example.com\nchef@example.com")
    assert bt_49(customer_address=several) == "eingang@example.com"
    # An address without one: the customer's primary contact's, as the contact holds it.
    assert bt_49(customer_address=billed_to(" "), customer_contact=primary) == (
        "zentrale@example.com"
    )
    listed = {"email_id": "", "email_ids": [{"email_id": ""}, {"email_id": "a@example.com"}]}
    assert bt_49(customer_address=billed_to(None), customer_contact=listed) == "a@example.com"
    # An address removed from the primary contact isn't taken from the customer's copy.
    assert bt_49(customer_address=billed_to(None), customer_contact={"email_id": None}) is None
    # The customer's copy, where it has no primary contact.
    assert bt_49(customer_address=billed_to(None)) == "info@example.com"
    # The contact person is the buyer's contact, not where the e-invoice goes: neither its address
    # nor the invoice's copy of it.
    assert bt_49(customer_address=billed_to(None), buyer_contact=person) == "info@example.com"
    assert bt_49(customer_address=billed_to(None), customer={"email_id": None}) is None


def test_the_contact_person_is_the_buyers_contact() -> None:
    person = {
        "full_name": "Eva Einkauf",
        "phone": "",
        "mobile_no": "+43 664 1234567",
        "email_id": "",
        "email_ids": [{"email_id": "eva.einkauf@example.com"}],
    }
    buyer = to_invoice(records(buyer_contact=person)).buyer
    assert buyer is not None
    # BG-9: BT-56, BT-57, BT-58.
    assert buyer.contact == Contact(
        point="Eva Einkauf", telephone="+43 664 1234567", email="eva.einkauf@example.com"
    )
    numbers = {"full_name": "Eva Einkauf", "phone_nos": [{"phone": "+43 1 7654321"}]}
    buyer = to_invoice(records(buyer_contact=numbers)).buyer
    assert buyer is not None
    assert buyer.contact == Contact(point="Eva Einkauf", telephone="+43 1 7654321")
    # Without a contact person, no BG-9.
    buyer = to_invoice(records()).buyer
    assert buyer is not None
    assert buyer.contact is None


def default_lines() -> list[dict[str, Any]]:
    """The lines of the invoice `records` gives."""
    return cast("list[dict[str, Any]]", records()["invoice"]["items"])


def referenced(**changes: object) -> Records:
    """The invoice of a project, its lines from one sales order, for a customer whose ID is a
    number and who knows the company by a supplier number; `changes` as `records` takes them."""
    invoice: dict[str, Any] = {
        "company": "Example GmbH",
        "customer": "CUST-2026-00001",
        "project": "PROJ-0001",
        "items": [dict(row, sales_order="SAL-ORD-2026-00001") for row in default_lines()],
    }
    invoice.update(cast("dict[str, Any]", changes.pop("invoice", {})))
    numbers = [
        {"company": "Other GmbH", "supplier_number": "L-9"},
        {"company": "Example GmbH", "supplier_number": "L-4711"},
    ]
    customer: dict[str, Any] = {"email_id": "info@example.com", "supplier_numbers": numbers}
    customer.update(cast("dict[str, Any]", changes.pop("customer", {})))
    changes.setdefault("customer_naming", "Naming Series")
    return records(invoice=invoice, customer=customer, **changes)


def test_the_references_erpnext_holds() -> None:
    invoice = to_invoice(referenced())
    # BT-11 is the buyer's project; ERPNext's project is the seller's.
    assert invoice.project_reference is None
    assert invoice.sales_order_reference == "SAL-ORD-2026-00001"  # BT-14
    assert invoice.seller is not None
    assert invoice.seller.identifiers == (Identifier(value="L-4711"),)  # BT-29
    assert invoice.buyer is not None
    assert invoice.buyer.identifiers == (Identifier(value="CUST-2026-00001"),)  # BT-46
    labels = term_labels(referenced())
    assert (labels["BT-14"], labels["BT-29"], labels["BT-46"]) == (
        "Sales Order",
        "Supplier Numbers (Customer)",
        "Customer",
    )


def test_references_erpnext_doesnt_hold_for_this_invoice_are_left_out() -> None:
    lines = default_lines()
    # Lines from two sales orders; a line without one doesn't count.
    two = [dict(lines[0], sales_order="SAL-ORD-1"), dict(lines[1], sales_order="SAL-ORD-2")]
    assert to_invoice(referenced(invoice={"items": two})).sales_order_reference is None
    one = [dict(lines[0], sales_order="SAL-ORD-1"), dict(lines[1], sales_order=None)]
    assert to_invoice(referenced(invoice={"items": one})).sales_order_reference == "SAL-ORD-1"
    # A supplier number for another company only.
    other = {"supplier_numbers": [{"company": "Other GmbH", "supplier_number": "L-9"}]}
    seller = to_invoice(referenced(customer=other)).seller
    assert seller is not None
    assert seller.identifiers == ()
    # A row that names no company is the number, where no row names the invoice's.
    unnamed = {"supplier_numbers": [{"company": None, "supplier_number": "L-1"}]}
    seller = to_invoice(referenced(customer=unnamed)).seller
    assert seller is not None
    assert seller.identifiers == (Identifier(value="L-1"),)
    # A customer named after itself, and a site that names customers by their name, where an ID
    # can differ from the name without being a number, as `Example AG - 1`.
    for changes in (
        {"invoice": {"customer": "Example AG"}},
        {"invoice": {"customer": "Example AG - 1"}, "customer_naming": "Customer Name"},
    ):
        buyer = to_invoice(referenced(**changes)).buyer
        assert buyer is not None
        assert buyer.identifiers == ()
    # Without any of them.
    plain = to_invoice(records())
    assert plain.sales_order_reference is None
    # A finding on BT-29, as BR-CO-26's, names the customer's field only where it gave BT-29.
    assert "BT-29" not in term_labels(records())


@pytest.mark.parametrize("profile", ["EN 16931", "XRechnung"])
def test_the_references_are_written_in_both_profiles(profile: str) -> None:
    written = write_cii(to_invoice(referenced(profile=profile)), timeout=60)
    for reference in (b"SAL-ORD-2026-00001", b"L-4711", b"CUST-2026-00001"):
        assert reference in written
    assert b"PROJ-0001" not in written


# The fields the draft's check leads to (REQ-002-PRS-F018)


def named_records(**changes: object) -> Records:
    """`referenced`, with a contact person and the names of the bank account and its bank."""
    account = {"name": "Example GmbH - Bank", "iban": IBAN, "bank": "Example Bank"}
    values: dict[str, Any] = {
        "invoice": {"contact_person": "Einkauf-Example AG"},
        "buyer_contact": {"name": "Einkauf-Example AG", "email_id": "einkauf@example.com"},
        "customer_address": billed_to("eingang@example.com"),
        "bank_account": BankAccountRecord(account=account, swift_number=BIC),
    }
    values.update(changes)
    invoice = dict(cast("dict[str, Any]", referenced()["invoice"]))
    invoice.update(values.pop("invoice"))
    return referenced(invoice=invoice, **values)


def test_each_term_read_from_a_field_leads_to_it() -> None:
    named = named_records()
    targets = term_targets(named)
    assert targets["BT-10"] == Target("Sales Invoice", NUMBER, BUYER_REFERENCE)
    assert targets["BT-24"] == Target("Sales Invoice", NUMBER, PROFILE)
    assert targets["BT-129"] == Target("Sales Invoice", NUMBER, "items")
    # A field the invoice copies from another record leads to that record's.
    assert targets["BT-31"] == Target("Company", "Example GmbH", "tax_id")
    assert targets["BT-48"] == Target("Customer", "CUST-2026-00001", "tax_id")
    assert targets["BT-34"] == Target("Company", "Example GmbH", "email")
    assert targets["BT-29"] == Target("Customer", "CUST-2026-00001", "supplier_numbers")
    assert targets["BT-49"] == Target("Address", "Example AG-Billing", "email_id")
    assert targets["BT-38"] == Target("Address", "Example GmbH-Billing", "pincode")
    assert targets["BT-53"] == Target("Address", "Example AG-Billing", "pincode")
    assert targets["BT-84"] == Target("Bank Account", "Example GmbH - Bank", "iban")
    assert targets["BT-86"] == Target("Bank", "Example Bank", "swift_number")
    # Each term whose label names one field leads to it.
    assert set(targets) == set(term_labels(named))


def test_the_buyers_e_mail_leads_to_the_billing_address() -> None:
    # Also where the customer's primary contact gives none: the address is where it belongs.
    primary = referenced(
        customer={"customer_primary_contact": "Zentrale-Example AG"},
        customer_contact={"name": "Zentrale-Example AG", "email_id": None},
    )
    assert term_targets(primary)["BT-49"] == Target("Address", "Example AG-Billing", "email_id")
    # Without a customer address: to the invoice's field.
    nowhere = referenced(invoice={"customer_address": None}, customer={"email_id": None})
    assert term_targets(nowhere)["BT-49"] == Target("Sales Invoice", NUMBER, "customer_address")


def test_a_term_of_several_fields_leads_nowhere() -> None:
    # No mode of payment: the payment schedule or the app's setting (BT-81).
    unpaid = named_records(means_code=None)
    assert "BT-81" in term_labels(unpaid)
    assert "BT-81" not in term_targets(unpaid)


def test_a_refusal_leads_to_the_field_it_names() -> None:
    company = COMPANY | {TAX_NUMBER: "12/345/67890"}
    mistyped = named_records(company=company, invoice={"company_tax_id": "DE123.456.789"})
    with pytest.raises(MappingError) as refused:
        to_invoice(mistyped)
    assert refusal_target(mistyped, refused.value) == Target("Company", "Example GmbH", "tax_id")
    # A line's, to the invoice's table and the row.
    lines = default_lines()
    rates = named_records(invoice={"items": [lines[0], dict(lines[1], item_tax_rate="{")]})
    with pytest.raises(MappingError) as refused:
        to_invoice(rates)
    assert refusal_target(rates, refused.value) == Target("Sales Invoice", NUMBER, "items", 2)
    # One refused before the records are read, from the invoice alone.
    schedule = MappingError("Differs", field="Mode of Payment (Payment Schedule)", row=2)
    assert invoice_refusal_target(rates["invoice"], schedule) == Target(
        "Sales Invoice", NUMBER, "payment_schedule", 2
    )
    # One that names no field the check knows, or none, leads nowhere.
    assert refusal_target(rates, MappingError("Unknown", field="Somewhere")) is None
    assert refusal_target(rates, MappingError("Unknown")) is None


# Delivery


def test_the_delivery_date() -> None:
    delivery = to_invoice(records()).delivery
    assert delivery is not None
    assert delivery.date == date(2026, 11, 25)  # BT-72
    # The shipping address is the customer address: no deliver-to address.
    assert delivery.address_line_1 is None


def test_a_shipping_address_other_than_the_customer_address_is_the_deliver_to_address() -> None:
    delivery = to_invoice(
        records(
            invoice={"shipping_address_name": "Example AG-Shipping"},
            shipping_address=address(SHIPPING_ADDRESS, "at"),
        )
    ).delivery
    assert delivery is not None
    assert (
        delivery.address_line_1,  # BT-75
        delivery.city,  # BT-77
        delivery.post_code,  # BT-78
        delivery.country_code,  # BT-80
    ) == ("Lagerstraße 3", "Graz", "8010", "AT")


def test_payment_to_a_bank_account_states_the_iban() -> None:
    # The means code 42, as for a "Bank" mode of payment.
    instructions = to_invoice(records(means_code="42")).payment_instructions
    assert instructions is not None
    (transfer,) = instructions.credit_transfers
    assert transfer.account_id == "DE79000000001234567890"  # BT-84


def test_from_date_and_to_date_give_the_invoicing_period() -> None:
    invoice = to_invoice(
        records(invoice={"from_date": date(2026, 11, 1), "to_date": date(2026, 11, 30)})
    )
    assert invoice.invoicing_period is not None
    assert (invoice.invoicing_period.start, invoice.invoicing_period.end) == (  # BT-73, BT-74
        date(2026, 11, 1),
        date(2026, 11, 30),
    )


def test_delivery_notes_of_several_days_give_the_invoicing_period() -> None:
    notes = (date(2026, 11, 3), date(2026, 11, 5))
    invoice = to_invoice(records(delivery_period=notes))
    assert invoice.invoicing_period is not None
    assert (invoice.invoicing_period.start, invoice.invoicing_period.end) == notes  # BG-14
    assert invoice.delivery is not None
    assert invoice.delivery.date == date(2026, 11, 25)  # BT-72, the field's
    # The invoice's own From and To Date first.
    own = {"from_date": date(2026, 11, 1), "to_date": date(2026, 11, 30)}
    invoice = to_invoice(records(invoice=own, delivery_period=notes))
    assert invoice.invoicing_period is not None
    assert invoice.invoicing_period.start == date(2026, 11, 1)


def test_the_period_of_delivery_notes_names_no_field() -> None:
    notes = (date(2026, 11, 3), date(2026, 11, 5))
    labels = term_labels(records(delivery_period=notes))
    assert "BT-73" not in labels
    assert "BT-74" not in labels
    own = {"from_date": date(2026, 11, 1), "to_date": date(2026, 11, 30)}
    assert term_labels(records(invoice=own, delivery_period=notes))["BT-73"] == "From Date"


def test_from_date_alone_gives_no_invoicing_period() -> None:
    invoice = to_invoice(records(invoice={"from_date": date(2026, 11, 1)}))
    assert invoice.invoicing_period is None  # BG-14


# Empty values (REQ-001-PRS-F001)


def test_empty_values_give_empty_terms() -> None:
    invoice = to_invoice(
        records(
            invoice={
                "name": None,
                "posting_date": None,
                "currency": "",
                "customer_name": " ",
                "due_date": None,
                "payment_schedule": [],
                BUYER_REFERENCE: None,
                "po_no": "",
                "company_tax_id": None,
                "tax_id": " ",
                "company_address": None,
                "customer_address": None,
                "shipping_address_name": None,
                "company_contact_person": None,
                DELIVERY_DATE: None,
            },
            company={"company_name": None, "email": "", "phone_no": None},
            company_address=None,
            customer_address=None,
            shipping_address=None,
            company_contact=None,
            submitted_by=None,
            customer={"email_id": None},
            means_code=None,
            bank_account=None,
        )
    )
    assert (invoice.number, invoice.issue_date, invoice.currency_code) == (None, None, None)
    assert invoice.due_date is None  # BT-9
    assert invoice.payment_terms is None  # BT-20
    assert invoice.buyer_reference is None  # BT-10
    assert invoice.purchase_order_reference is None  # BT-13
    assert invoice.delivery is None  # BT-72, BG-15
    seller, buyer = invoice.seller, invoice.buyer
    assert seller is not None
    assert buyer is not None
    assert (seller.vat_id, seller.tax_registration_id, seller.electronic_address) == (
        None,
        None,
        None,
    )
    assert seller.name is None  # BT-27
    assert buyer.name is None  # BT-44
    assert seller.address_line_1 is None  # BG-5
    assert seller.country_code is None
    assert seller.contact is None  # BG-6
    assert (buyer.vat_id, buyer.electronic_address, buyer.address_line_1) == (None, None, None)
    assert invoice.payment_instructions is None  # BG-16


# The lines


def test_each_line_gives_its_terms() -> None:
    first, second = to_invoice(records()).lines
    assert first.id == "1"  # BT-126
    assert str(first.quantity) == "2.000"  # BT-129, at the field's precision
    assert first.unit_code == "C62"  # BT-130
    assert str(first.net_amount) == "100.00"  # BT-131
    assert str(first.net_price) == "50.00"  # BT-146
    assert first.item_name == "Beratung"  # BT-153
    assert first.item_description == "Beratung vor Ort"  # BT-154
    assert first.seller_item_id == "Consulting"  # BT-155
    assert first.vat_category_code == "S"  # BT-151
    assert first.vat_rate == Decimal(19)  # BT-152
    assert (second.id, str(second.quantity), second.unit_code) == ("2", "1.500", "HUR")


def test_a_description_is_plain_text_with_its_paragraphs_and_line_breaks() -> None:
    description = "<p>Repair &amp; service</p><p>Heater<br>Model 2</p>"
    invoice = to_invoice(
        records(invoice={"items": [line(1, description=description)]}, line_codes=[codes()])
    )
    assert invoice.lines[0].item_description == "Repair & service\nHeater\nModel 2"  # BT-154


def test_a_lines_rate_is_the_sum_of_the_tax_rows_rates() -> None:
    invoice = to_invoice(
        records(invoice={"taxes": [tax(VAT_19, 10.0, 22.0), tax(VAT_7, 9.0, 19.8)]})
    )
    assert {line.vat_rate for line in invoice.lines} == {Decimal(19)}  # BT-152


def test_a_lines_item_tax_template_gives_its_rate() -> None:
    reduced = line(
        2,
        amount=50.0,
        net_amount=50.0,
        rate=25.0,
        item_tax_template="Reduced - EX",
        item_tax_rate=f'{{"{VAT_19}": 7.0}}',
    )
    invoice = to_invoice(
        records(
            invoice={
                "items": [line(1), reduced],
                "net_total": 150.0,
                "total_taxes_and_charges": 22.5,
                "grand_total": 172.5,
            }
        )
    )
    assert [line.vat_rate for line in invoice.lines] == [Decimal(19), Decimal(7)]  # BT-152


def test_a_tax_account_not_applicable_to_the_line_adds_nothing_to_its_rate() -> None:
    # ERPNext's item tax template marks the account N/A; the row's own rate doesn't apply either.
    invoice = to_invoice(
        records(
            invoice={
                "items": [
                    line(1, item_tax_rate=f'{{"{VAT_19}": 19.0, "{VAT_7}": "N/A"}}'),
                    line(2, qty=1.5, rate=80.0, amount=120.0, net_amount=120.0),
                ],
                "taxes": [tax(VAT_19, 19.0, 41.8), tax(VAT_7, 7.0, 8.4)],
            },
        )
    )
    assert [line.vat_rate for line in invoice.lines] == [Decimal(19), Decimal(26)]


@pytest.mark.parametrize(
    ("description", "text"),
    [
        # White space within a paragraph, a line break in the source too, shows as one space.
        ("<p>Repair  of the\n  <b>heater</b></p>", "Repair of the heater"),
        # Table cells apart, rows on lines of their own.
        (
            "<table><tr><td>Size</td><td>10 mm</td></tr>"
            "<tr><td>Colour</td><td>red</td></tr></table>",
            "Size 10 mm\nColour red",
        ),
        # What a browser doesn't show isn't text.
        ("<style>p {color: red}</style><p>Heater</p><script>x()</script>", "Heater"),
        # Text without tags is taken as stored, with its own line breaks and angle brackets.
        ("Kabel <ca. 2 m\nx<y and z>w", "Kabel <ca. 2 m\nx<y and z>w"),
        (None, None),
    ],
)
def test_a_description_as_text(description: str | None, text: str | None) -> None:
    invoice = to_invoice(
        records(invoice={"items": [line(1, description=description)]}, line_codes=[codes()])
    )
    assert invoice.lines[0].item_description == text  # BT-154


def test_a_line_with_a_negative_price_states_its_quantity_negative_and_its_price_positive() -> None:
    discount = line(2, qty=1.0, rate=-10.0, amount=-10.0, net_amount=-10.0)
    invoice = to_invoice(
        records(
            invoice={
                "items": [line(1), discount],
                "taxes": [tax(VAT_19, 19.0, 17.1)],
                "net_total": 90.0,
                "total_taxes_and_charges": 17.1,
                "base_total_taxes_and_charges": 17.1,
                "grand_total": 107.1,
            }
        )
    )
    second = invoice.lines[1]
    assert (str(second.quantity), str(second.net_price), str(second.net_amount)) == (
        "-1.000",  # BT-129
        "10.00",  # BT-146
        "-10.00",  # BT-131
    )


def test_a_returned_line_with_a_negative_price_states_its_price_positive() -> None:
    discount = line(1, qty=-1.0, rate=-10.0, amount=10.0, net_amount=10.0)
    invoice = to_invoice(
        records(invoice={"is_return": 1, "items": [discount]}, line_codes=[codes()])
    )
    (first,) = invoice.lines
    assert (str(first.quantity), str(first.net_price), str(first.net_amount)) == (
        "-1.000",
        "10.00",
        "-10.00",
    )


@pytest.mark.parametrize("value", ["abc", [2]])
def test_a_line_number_that_isnt_one_is_refused_naming_its_row(value: object) -> None:
    items = [line(1), line(2, qty=value)]
    with pytest.raises(MappingError) as refused:
        to_invoice(records(invoice={"items": items}))
    assert (refused.value.term, refused.value.field, refused.value.row) == (
        "BT-129",
        "Quantity",
        2,
    )


@pytest.mark.parametrize("rates", ["{", "[19]"])
def test_item_tax_rates_that_arent_any_are_refused_naming_the_row(rates: str) -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(records(invoice={"items": [line(1, item_tax_rate=rates)]}, line_codes=[codes()]))
    assert (refused.value.field, refused.value.row) == ("Item Tax Rate", 1)


def test_an_invoice_without_lines_has_no_vat_breakdown() -> None:
    invoice = to_invoice(
        records(invoice={"items": [], "total_taxes_and_charges": 0.0}, line_codes=[])
    )
    assert (invoice.lines, invoice.vat_breakdown) == ((), ())


def test_the_line_codes_must_match_the_lines() -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(records(line_codes=[codes()]))
    assert refused.value.field == "Items"


# VAT


def two_rates(**changes: Any) -> Records:
    """A line of 100.05 at 19 % and one of 10.05 at 7 %."""
    invoice: dict[str, object] = {
        "items": [
            line(1, qty=1.0, rate=100.05, amount=100.05, net_amount=100.05),
            line(
                2,
                qty=1.0,
                rate=10.05,
                amount=10.05,
                net_amount=10.05,
                item_tax_template="Reduced - EX",
                item_tax_rate=f'{{"{VAT_19}": 7.0}}',
            ),
        ],
        "taxes": [tax(VAT_19, 19.0, 19.71)],
        "net_total": 110.1,
        "total_taxes_and_charges": 19.71,
        "base_total_taxes_and_charges": 19.71,
        "grand_total": 129.81,
    }
    invoice.update(changes.pop("invoice", {}))
    return records(invoice=invoice, **changes)


def test_the_vat_breakdown_has_one_group_per_category_and_rate() -> None:
    breakdown = {
        (group.category_code, group.rate): group for group in to_invoice(two_rates()).vat_breakdown
    }
    standard, reduced = breakdown[("S", Decimal(19))], breakdown[("S", Decimal(7))]
    assert str(standard.taxable_amount) == "100.05"  # BT-116
    assert str(reduced.taxable_amount) == "10.05"
    # BT-117: 19 % of 100.05 is 19.0095, so 19.01; 7 % of 10.05 is 0.7035, so 0.70.
    assert (str(standard.tax_amount), str(reduced.tax_amount)) == ("19.01", "0.70")


def test_the_largest_group_takes_the_difference_to_erpnexts_total_taxes() -> None:
    # ERPNext's taxes, summed line by line, come to one cent more.
    invoice = to_invoice(
        two_rates(invoice={"total_taxes_and_charges": 19.72, "grand_total": 129.82})
    )
    amounts = {group.rate: group.tax_amount for group in invoice.vat_breakdown}
    assert (str(amounts[Decimal(19)]), str(amounts[Decimal(7)])) == ("19.02", "0.70")
    assert invoice.totals is not None
    assert sum(amount for amount in amounts.values() if amount) == invoice.totals.vat_total


def test_an_exempt_group_takes_no_cent_however_large() -> None:
    zero = f'{{"{VAT_19}": 0.0}}'
    reduced = f'{{"{VAT_19}": 7.0}}'
    invoice = to_invoice(
        records(
            invoice={
                "items": [
                    line(
                        1,
                        qty=1.0,
                        rate=1000.0,
                        amount=1000.0,
                        net_amount=1000.0,
                        item_tax_rate=zero,
                    ),
                    line(2, qty=1.0, rate=0.5, amount=0.5, net_amount=0.5),
                    line(3, qty=1.0, rate=0.5, amount=0.5, net_amount=0.5, item_tax_rate=reduced),
                ],
                "net_total": 1001.0,
                # 0.095 and 0.035 round to 0.10 and 0.04; ERPNext's total is 0.13.
                "total_taxes_and_charges": 0.13,
                "base_total_taxes_and_charges": 0.13,
                "grand_total": 1001.13,
            },
            line_codes=[codes("E", code="VATEX-EU-132"), codes(), codes()],
        )
    )
    amounts = {group.rate: group.tax_amount for group in invoice.vat_breakdown}
    assert str(amounts[Decimal(0)]) == "0.00"  # BT-117 of the exempt group
    assert (str(amounts[Decimal(19)]), str(amounts[Decimal(7)])) == ("0.09", "0.04")


def test_total_taxes_without_a_group_with_a_rate_are_refused() -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(
            records(
                invoice={"taxes": [tax(VAT_19, 0.0, 0.0)], "total_taxes_and_charges": 0.01},
                line_codes=[codes("E", code="VATEX-EU-132"), codes("E", code="VATEX-EU-132")],
            )
        )
    assert (refused.value.term, refused.value.field) == ("BT-117", "Total Taxes and Charges")


def test_an_exemption_reason_reaches_its_group() -> None:
    exempt = codes("E", code="VATEX-EU-132-1I", text="Exempt based on article 132, section 1 (i)")
    invoice = to_invoice(
        records(
            invoice={
                "items": [line(1)],
                "taxes": [tax(VAT_19, 0.0, 0.0)],
                "net_total": 100.0,
                "total_taxes_and_charges": 0.0,
                "base_total_taxes_and_charges": 0.0,
                "grand_total": 100.0,
            },
            line_codes=[exempt],
        )
    )
    (group,) = invoice.vat_breakdown
    assert (group.category_code, group.rate) == ("E", Decimal(0))
    assert group.exemption_reason_code == "VATEX-EU-132-1I"  # BT-121
    assert group.exemption_reason == "Exempt based on article 132, section 1 (i)"  # BT-120


def test_the_invoices_own_exemption_text_is_its_groups_exemption_reason() -> None:
    exempt = codes("E", code="VATEX-EU-132-1I", text="Exempt based on article 132, section 1 (i)")
    values = {
        "items": [line(1)],
        "taxes": [tax(VAT_19, 0.0, 0.0)],
        "net_total": 100.0,
        "total_taxes_and_charges": 0.0,
        "base_total_taxes_and_charges": 0.0,
        "grand_total": 100.0,
        # ERPNext Germany's field.
        "tax_exemption_reason": " Steuerfrei nach § 4 Nr. 14 UStG ",
    }
    invoice = to_invoice(records(invoice=values, line_codes=[exempt]))
    (group,) = invoice.vat_breakdown
    assert group.exemption_reason_code == "VATEX-EU-132-1I"  # BT-121
    assert group.exemption_reason == "Steuerfrei nach § 4 Nr. 14 UStG"  # BT-120
    # A group without an exemption reason code states the text alone, as the official rules ask
    # of some categories (BR-IC-10, BR-G-10).
    (group,) = to_invoice(records(invoice=values, line_codes=[codes("G")])).vat_breakdown
    assert (group.exemption_reason, group.exemption_reason_code) == (
        "Steuerfrei nach § 4 Nr. 14 UStG",
        None,
    )
    # A group whose code comes from an item tax template, the code's name: the invoice's text
    # is its taxes and charges template's.
    own = codes("E", code="VATEX-EU-132-1I", text="Exempt", item_template=True)
    (group,) = to_invoice(records(invoice=values, line_codes=[own])).vat_breakdown
    assert group.exemption_reason == "Exempt"
    # A group of a category that states no exemption reason, none (BR-S-10, BR-Z-10).
    for category in ("S", "Z"):
        plain = [codes(category)]
        (group,) = to_invoice(records(invoice=values, line_codes=plain)).vat_breakdown
        assert (group.exemption_reason, group.exemption_reason_code) == (None, None)
    # Empty, the code's name.
    values["tax_exemption_reason"] = " "
    (group,) = to_invoice(records(invoice=values, line_codes=[exempt])).vat_breakdown
    assert group.exemption_reason == "Exempt based on article 132, section 1 (i)"


def test_lines_of_one_group_with_different_exemption_reasons_are_refused() -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(
            records(
                invoice={"taxes": [tax(VAT_19, 0.0, 0.0)], "total_taxes_and_charges": 0.0},
                line_codes=[codes("E", code="VATEX-EU-132"), codes("E", code="VATEX-EU-143")],
            )
        )
    assert (refused.value.term, refused.value.field) == ("BT-121", "Items")


def test_an_intra_community_supply_without_a_shipping_address_delivers_to_the_customer() -> None:
    invoice = to_invoice(
        records(
            invoice={
                "taxes": [tax(VAT_19, 0.0, 0.0)],
                "total_taxes_and_charges": 0.0,
                "shipping_address_name": None,
            },
            line_codes=[codes("K"), codes("K", unit="HUR")],
        )
    )
    assert invoice.delivery is not None
    assert (invoice.delivery.address_line_1, invoice.delivery.country_code) == (  # BG-15
        "Beispielweg 2",
        "AT",
    )


# The additional discount


@pytest.mark.parametrize(
    ("net_19", "net_7", "taxes"),
    [
        # 10 % off the net total.
        (90.0, 45.0, 20.25),
        # 10 % off the grand total: ERPNext takes it off the lines' net amounts.
        (90.04, 44.98, 20.26),
    ],
)
def test_the_additional_discount_gives_one_allowance_per_rate(
    net_19: float, net_7: float, taxes: float
) -> None:
    net_total = round(net_19 + net_7, 2)
    invoice = to_invoice(
        records(
            invoice={
                "items": [
                    line(1, net_amount=net_19),
                    line(
                        2,
                        qty=1.0,
                        amount=50.0,
                        net_amount=net_7,
                        item_tax_template="Reduced - EX",
                        item_tax_rate=f'{{"{VAT_19}": 7.0}}',
                    ),
                ],
                "taxes": [tax(VAT_19, 19.0, taxes)],
                "net_total": net_total,
                "total_taxes_and_charges": taxes,
                "base_total_taxes_and_charges": taxes,
                "grand_total": round(net_total + taxes, 2),
            }
        )
    )
    allowances = {allowance.vat_rate: allowance for allowance in invoice.allowances}
    assert allowances[Decimal(19)] == AllowanceCharge(  # BG-20
        amount=Decimal("100.00") - Decimal(str(net_19)).quantize(Decimal("0.01")),  # BT-92
        reason_code="95",  # BT-98
        vat_category_code="S",  # BT-95
        vat_rate=Decimal(19),  # BT-96
    )
    totals = invoice.totals
    assert totals is not None
    assert totals.allowance_total == sum(a.amount for a in invoice.allowances if a.amount)  # BT-107
    # BR-CO-13: BT-109 is BT-106 less BT-107.
    assert totals.line_net_total is not None
    assert totals.total_without_vat == totals.line_net_total - (totals.allowance_total or 0)
    assert str(totals.total_without_vat) == f"{net_total:.2f}"


# The totals


def test_the_totals() -> None:
    totals = to_invoice(records()).totals
    assert totals is not None
    assert str(totals.line_net_total) == "220.00"  # BT-106
    assert str(totals.total_without_vat) == "220.00"  # BT-109
    assert str(totals.vat_total) == "41.80"  # BT-110
    assert str(totals.total_with_vat) == "261.80"  # BT-112
    assert str(totals.amount_due) == "261.80"  # BT-115
    # Zero, and so empty: BT-107, BT-113, BT-114.
    assert (totals.allowance_total, totals.prepaid_amount, totals.rounding_amount) == (
        None,
        None,
        None,
    )


def test_a_rounding_adjustment_is_added_to_the_amount_due() -> None:
    totals = to_invoice(records(invoice={"rounding_adjustment": 0.2})).totals
    assert totals is not None
    assert str(totals.rounding_amount) == "0.20"  # BT-114
    assert str(totals.amount_due) == "262.00"  # BT-115


def test_an_advance_is_paid_already() -> None:
    # As allocated; ERPNext's "Total Advance" lags behind on an invoice submitted in one step.
    advances = [{"allocated_amount": 60.0}, {"allocated_amount": 40.0}]
    totals = to_invoice(records(invoice={"advances": advances, "total_advance": 0.0})).totals
    assert totals is not None
    assert str(totals.prepaid_amount) == "100.00"  # BT-113
    assert str(totals.amount_due) == "161.80"  # BT-115


def test_a_pos_payment_less_its_change_is_paid_already() -> None:
    totals = to_invoice(
        records(invoice={"is_pos": 1, "paid_amount": 300.0, "change_amount": 38.2})
    ).totals
    assert totals is not None
    assert str(totals.prepaid_amount) == "261.80"  # BT-113
    assert totals.amount_due is not None
    assert totals.amount_due.is_zero()  # BT-115


def test_a_foreign_currency_invoice_states_its_vat_in_the_companys_currency_too() -> None:
    invoice = to_invoice(
        records(
            invoice={
                "currency": "USD",
                "conversion_rate": 0.9,
                # A cent off the tax rows, as ERPNext converts the total on its own; the rows
                # are what it books.
                "base_total_taxes_and_charges": 37.63,
                "taxes": [tax(VAT_19, 19.0, 41.8, base=37.62)],
                # The receivable account is in euros, and so is the advance: 90 EUR, 100 USD.
                "party_account_currency": "EUR",
                "advances": [{"allocated_amount": 90.0}],
            }
        )
    )
    assert invoice.currency_code == "USD"  # BT-5
    assert invoice.tax_currency_code == "EUR"  # BT-6
    totals = invoice.totals
    assert totals is not None
    assert str(totals.vat_total_in_tax_currency) == "37.62"  # BT-111
    assert str(totals.prepaid_amount) == "100.00"  # BT-113, in dollars
    assert str(totals.amount_due) == "161.80"  # BT-115
    # Without tax rows, as an export, at the field's places.
    export: dict[str, object] = {
        "currency": "USD",
        "conversion_rate": 0.9,
        "party_account_currency": "EUR",
        "taxes": [],
        "total_taxes_and_charges": 0.0,
        "grand_total": 220.0,
    }
    totals = to_invoice(
        records(invoice=export, line_codes=[codes("G"), codes("G", unit="HUR")])
    ).totals
    assert totals is not None
    assert str(totals.vat_total_in_tax_currency) == "0.00"  # BT-111


def test_an_advance_in_another_currency_without_an_exchange_rate_is_refused() -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(
            records(
                invoice={
                    "currency": "USD",
                    "conversion_rate": 0.0,
                    "party_account_currency": "EUR",
                    "advances": [{"allocated_amount": 90.0}],
                }
            )
        )
    assert (refused.value.term, refused.value.field) == ("BT-113", "Exchange Rate")


def test_a_company_without_a_default_currency_states_no_tax_currency() -> None:
    invoice = to_invoice(
        records(
            invoice={"currency": "USD"},
            company={"company_name": "Example GmbH", "default_currency": None},
        )
    )
    assert invoice.tax_currency_code is None  # BT-6
    assert invoice.totals is not None
    assert invoice.totals.vat_total_in_tax_currency is None  # BT-111


@pytest.mark.parametrize(
    ("changes", "term"),
    [
        ({"invoice": {"currency": 978}}, "BT-5"),
        ({"company": {"company_name": "Example GmbH", "default_currency": 1}}, "BT-6"),
    ],
)
def test_a_currency_that_isnt_text_is_refused_naming_its_term(
    changes: dict[str, Any], term: str
) -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(records(**changes))
    assert refused.value.term == term


def test_an_invoice_in_the_companys_currency_states_no_tax_currency() -> None:
    invoice = to_invoice(records())
    assert invoice.tax_currency_code is None  # BT-6
    assert invoice.totals is not None
    assert invoice.totals.vat_total_in_tax_currency is None  # BT-111


# Returns


def test_a_return_states_its_quantities_and_amounts_positive_and_its_rates_unchanged() -> None:
    invoice = to_invoice(
        records(
            invoice={
                "is_return": 1,
                "return_against": "ACC-SINV-2026-00000",
                "items": [
                    line(1, qty=-2.0, amount=-100.0, net_amount=-100.0),
                    line(2, qty=-1.5, uom="Hour", rate=80.0, amount=-120.0, net_amount=-120.0),
                ],
                "taxes": [tax(VAT_19, 19.0, -41.8)],
                "net_total": -220.0,
                "total_taxes_and_charges": -41.8,
                "base_total_taxes_and_charges": -41.8,
                "grand_total": -261.8,
            },
            returned_invoice={"posting_date": date(2026, 10, 30)},
        )
    )
    first = invoice.lines[0]
    assert (str(first.quantity), str(first.net_amount), str(first.net_price)) == (
        "2.000",
        "100.00",
        "50.00",
    )
    assert first.vat_rate == Decimal(19)
    (group,) = invoice.vat_breakdown
    assert (str(group.taxable_amount), str(group.tax_amount)) == ("220.00", "41.80")
    totals = invoice.totals
    assert totals is not None
    assert (str(totals.total_with_vat), str(totals.amount_due)) == ("261.80", "261.80")


# The payment (REQ-002-PRS-F020, BG-16)


def test_a_credit_transfer_gives_the_bank_accounts_iban_and_bic() -> None:
    assert to_invoice(records()).payment_instructions == PaymentInstructions(
        means_code="58",  # BT-81
        remittance_information=NUMBER,  # BT-83
        credit_transfers=(
            CreditTransfer(
                account_id="DE79000000001234567890",  # BT-84, without spaces
                provider_id=BIC,  # BT-86
            ),
        ),
    )


def test_a_credit_transfer_other_than_sepa_gives_the_bank_account_too() -> None:
    instructions = to_invoice(records(means_code="30")).payment_instructions
    assert instructions is not None
    assert instructions.means_code == "30"
    assert [transfer.account_id for transfer in instructions.credit_transfers] == [
        "DE79000000001234567890"
    ]


def test_a_payment_other_than_a_credit_transfer_gives_no_bank_account() -> None:
    assert to_invoice(records(means_code="10")).payment_instructions == PaymentInstructions(
        means_code="10", remittance_information=NUMBER
    )


@pytest.mark.parametrize(
    "bank_account",
    [None, BankAccountRecord(account={"iban": " "}, swift_number=None)],
)
def test_a_credit_transfer_without_an_iban_or_bic_states_none(
    bank_account: BankAccountRecord | None,
) -> None:
    assert to_invoice(
        records(bank_account=bank_account)
    ).payment_instructions == PaymentInstructions(means_code="58", remittance_information=NUMBER)


def test_a_credit_transfer_without_a_bank_account_names_where_erpnext_takes_it() -> None:
    # The official rules report the account missing (BR-61); the field to fix is where ERPNext
    # looks for the account, not the IBAN of one that isn't there.
    labels = term_labels(records(bank_account=None))
    where = (
        "Company Bank Account (Customer) or Is Default Account and Is Company Account "
        "(Bank Account)"
    )
    # BR-61, and on XRechnung BR-DE-23-a, which names BG-17.
    assert (labels["BT-84"], labels["BG-17"]) == (where, where)
    assert term_labels(records())["BT-84"] == "IBAN (Bank Account)"
    assert "BG-17" not in term_labels(records())


def test_an_invoice_without_a_mode_of_payment_names_where_it_comes_from() -> None:
    # XRechnung requires payment instructions (BR-DE-1), which the mode of payment gives.
    labels = term_labels(records(means_code=None))
    default = "Default mode of payment (Haflinger Saddle Settings)"
    where = f"Mode of Payment (Payment Schedule) or {default}"
    assert (labels["BG-16"], labels["BT-81"]) == (where, where)
    assert "BG-16" not in term_labels(records())
    # ERPNext clears the payment schedule of a return, a POS and an opening invoice; a POS
    # invoice's mode comes from its payments.
    for invoice, where in (
        ({"is_return": 1, "return_against": "ACC-SINV-2026-00000"}, default),
        ({"is_opening": "Yes"}, default),
        ({"is_pos": 1}, f"Mode of Payment (Sales Invoice Payment) or {default}"),
    ):
        assert term_labels(records(means_code=None, invoice=invoice))["BG-16"] == where


def test_a_group_without_an_exemption_reason_names_the_template_it_takes_its_category_from() -> (
    None
):
    # The official rules ask an exempt group for its exemption reason (BR-E-10); the template
    # that gives the category is where the reason is linked.
    values = {
        "items": [line(1)],
        "taxes": [tax(VAT_19, 0.0, 0.0)],
        "net_total": 100.0,
        "total_taxes_and_charges": 0.0,
        "base_total_taxes_and_charges": 0.0,
        "grand_total": 100.0,
    }
    for item_template, where in (
        (False, "Sales Taxes and Charges Template"),
        (True, "Item Tax Template (Sales Invoice Item)"),
    ):
        exempt = records(invoice=values, line_codes=[codes("E", item_template=item_template)])
        (group,) = to_invoice(exempt).vat_breakdown
        assert (group.exemption_reason, group.exemption_reason_code) == (None, None)
        labels = term_labels(exempt)
        assert (labels["BT-120"], labels["BT-121"]) == (where, where)
    # With a reason, the group's terms name no template.
    exempt = records(invoice=values, line_codes=[codes("E", code="VATEX-EU-132", text="Exempt")])
    assert "BT-121" not in term_labels(exempt)
    # Where the invoice has its own exemption text, left empty, the group would take it.
    own = records(invoice=values | {"tax_exemption_reason": None}, line_codes=[codes("E")])
    assert term_labels(own)["BT-120"] == "Sales Taxes and Charges Template or Tax Exemption Reason"
    # Each group without a reason, by where its own would come from.
    two = records(
        invoice=values | {"items": [line(1), line(2)], "net_total": 200.0, "grand_total": 200.0},
        line_codes=[codes("E", item_template=True), codes("AE")],
    )
    assert term_labels(two)["BT-120"] == (
        "Item Tax Template (Sales Invoice Item) or Sales Taxes and Charges Template"
    )


def test_a_bic_without_an_iban_states_no_account() -> None:
    # The official rules then report the account missing (BR-61).
    assert to_invoice(
        records(bank_account=BankAccountRecord(account={"iban": None}, swift_number=BIC))
    ).payment_instructions == PaymentInstructions(means_code="58", remittance_information=NUMBER)


def test_a_bic_is_stated_without_spaces_in_capitals() -> None:
    instructions = to_invoice(
        records(bank_account=BankAccountRecord(account={"iban": IBAN}, swift_number="examdeff xxx"))
    ).payment_instructions
    assert instructions is not None
    assert [transfer.provider_id for transfer in instructions.credit_transfers] == [BIC]


def test_an_iban_that_isnt_text_is_refused_naming_its_field() -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(records(bank_account=BankAccountRecord(account={"iban": 1}, swift_number=BIC)))
    assert (refused.value.term, refused.value.field) == ("BT-84", "IBAN (Bank Account)")


def test_the_invoices_name_is_the_payment_reference() -> None:
    instructions = to_invoice(records(means_code="59")).payment_instructions
    assert instructions is not None
    assert instructions.remittance_information == NUMBER  # BT-83
    # Payment instructions need a payment means (BR-49): without one, none.
    assert to_invoice(records(means_code=None)).payment_instructions is None
    # A credit note, which the customer doesn't pay, states none.
    returned = records(
        invoice={"is_return": 1, "return_against": "ACC-SINV-2026-00000"},
        returned_invoice={"posting_date": date(2026, 10, 30)},
    )
    instructions = to_invoice(returned).payment_instructions
    assert instructions is not None
    assert instructions.remittance_information is None


# The mode of payment (REQ-002-PRS-F014)


def schedule_row(**values: object) -> dict[str, object]:
    row: dict[str, object] = {
        "description": "Zahlbar innerhalb von 30 Tagen",
        "mode_of_payment": None,
        "payment_amount": 261.8,
        "discount_type": "Percentage",
        "discount": 0.0,
        "discount_date": None,
    }
    row.update(values)
    return row


def test_the_payment_schedules_mode_of_payment() -> None:
    invoice = records(
        invoice={
            "payment_schedule": [
                schedule_row(mode_of_payment="Bank Transfer", payment_amount=130.9),
                schedule_row(mode_of_payment=" ", payment_amount=0.0),
                schedule_row(mode_of_payment="Bank Transfer", payment_amount=130.9),
            ]
        }
    )["invoice"]
    assert mode_of_payment(invoice, PRECISIONS, "Cash") == ModeOfPayment(
        "Bank Transfer", "Mode of Payment (Payment Schedule)", 1
    )


def test_a_pos_invoices_mode_of_payment_is_the_one_paid_with() -> None:
    invoice = records(
        invoice={
            "is_pos": 1,
            "payment_schedule": [],
            "payments": [
                {"mode_of_payment": "Credit Card", "amount": 0.0},
                {"mode_of_payment": "Cash", "amount": 261.8},
            ],
        }
    )["invoice"]
    assert mode_of_payment(invoice, PRECISIONS, "Bank Transfer") == ModeOfPayment(
        "Cash", "Mode of Payment (Sales Invoice Payment)", 2
    )


def test_without_a_mode_of_payment_the_settings_is_taken() -> None:
    # A return, whose schedule ERPNext clears.
    invoice = records(invoice={"is_return": 1, "payment_schedule": []})["invoice"]
    assert mode_of_payment(invoice, PRECISIONS, "Bank Transfer") == ModeOfPayment(
        "Bank Transfer", DEFAULT_MODE_OF_PAYMENT, None
    )
    assert mode_of_payment(invoice, PRECISIONS, None) is None


def test_payments_rows_count_only_with_include_payment() -> None:
    invoice = records(invoice={"payments": [{"mode_of_payment": "Cash", "amount": 261.8}]})[
        "invoice"
    ]
    mode = mode_of_payment(invoice, PRECISIONS, "Bank Transfer")
    assert mode is not None
    assert mode.field == DEFAULT_MODE_OF_PAYMENT


@pytest.mark.parametrize(
    ("changes", "field", "row"),
    [
        (
            {
                "payment_schedule": [
                    schedule_row(mode_of_payment="Bank Transfer"),
                    schedule_row(mode_of_payment="Cash"),
                ]
            },
            "Mode of Payment (Payment Schedule)",
            2,
        ),
        (
            {
                "is_pos": 1,
                "payment_schedule": [],
                "payments": [
                    {"mode_of_payment": "Cash", "amount": 100.0},
                    {"mode_of_payment": "Credit Card", "amount": 0.0},
                    {"mode_of_payment": "Debit Card", "amount": 161.8},
                ],
            },
            "Mode of Payment (Sales Invoice Payment)",
            3,
        ),
    ],
)
def test_rows_naming_different_modes_of_payment_are_refused(
    changes: dict[str, object], field: str, row: int
) -> None:
    with pytest.raises(MappingError) as refused:
        mode_of_payment(records(invoice=changes)["invoice"], PRECISIONS, None)
    assert (refused.value.term, refused.value.field, refused.value.row) == (
        "BT-81",
        field,
        row,
    )


# Skonto (REQ-002-PRS-F016)


def test_skonto_follows_the_terms_description() -> None:
    schedule = [schedule_row(discount=2.0, discount_date=date(2026, 12, 8))]
    terms = to_invoice(records(invoice={"payment_schedule": schedule})).payment_terms
    assert terms == "Zahlbar innerhalb von 30 Tagen\n#SKONTO#TAGE=10#PROZENT=2.00#"  # BT-20
    assert read_skonto(terms) == (Skonto(days=10, percent=Decimal("2.00")),)


def test_skontos_days_count_from_the_posting_date_to_the_discount_date() -> None:
    # 10 days after the end of the invoice month, as ERPNext derives the discount date.
    schedule = [schedule_row(discount=2.0, discount_date="2026-12-10")]
    terms = to_invoice(records(invoice={"payment_schedule": schedule})).payment_terms
    assert read_skonto(terms) == (Skonto(days=12, percent=Decimal(2)),)


def test_skonto_after_an_advance_names_the_grand_total_as_its_base_amount() -> None:
    # ERPNext takes the percentage of the grand total, also of an invoice paid in part.
    schedule = [schedule_row(payment_amount=161.8, discount=3.0, discount_date=date(2026, 12, 5))]
    advances = [{"allocated_amount": 100.0}]
    terms = to_invoice(
        records(invoice={"advances": advances, "payment_schedule": schedule})
    ).payment_terms
    assert terms == (
        "Zahlbar innerhalb von 30 Tagen\n#SKONTO#TAGE=7#PROZENT=3.00#BASISBETRAG=261.80#"
    )


def test_skonto_after_a_rounding_names_the_grand_total_as_its_base_amount() -> None:
    schedule = [schedule_row(payment_amount=262.0, discount=2.0, discount_date=date(2026, 12, 8))]
    terms = to_invoice(
        records(invoice={"rounding_adjustment": 0.2, "payment_schedule": schedule})
    ).payment_terms
    assert terms == (
        "Zahlbar innerhalb von 30 Tagen\n#SKONTO#TAGE=10#PROZENT=2.00#BASISBETRAG=261.80#"
    )


def test_no_skonto_where_nothing_is_due() -> None:
    # ERPNext grants no discount on a row with nothing outstanding.
    schedule = [schedule_row(payment_amount=0.0, discount=2.0, discount_date=date(2026, 12, 8))]
    advances = [{"allocated_amount": 261.8}]
    terms = to_invoice(
        records(invoice={"advances": advances, "payment_schedule": schedule})
    ).payment_terms
    assert terms == "Zahlbar innerhalb von 30 Tagen"


def test_skonto_on_a_schedule_of_several_rows_is_refused_naming_the_schedule() -> None:
    # ERPNext takes the discount of each row still in time, of the grand total; refused before
    # the row's own discount type.
    schedule = [
        schedule_row(
            description="Hälfte bei Auftrag",
            payment_amount=130.9,
            discount=3.0,
            discount_date=date(2026, 12, 5),
            discount_type="Amount",
        ),
        schedule_row(description="Rest innerhalb von 30 Tagen", payment_amount=130.9),
    ]
    with pytest.raises(MappingError, match="a schedule of several rows") as refused:
        to_invoice(records(invoice={"payment_schedule": schedule}))
    assert (refused.value.term, refused.value.field, refused.value.row) == (
        "BT-20",
        "Payment Schedule",
        None,
    )


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"discount_type": "Amount"}, "Discount Type (Payment Schedule)"),
        ({"discount_type": None}, "Discount Type (Payment Schedule)"),
        ({"discount_date": None}, "Discount Date (Payment Schedule)"),
        ({"discount_date": date(2026, 11, 27)}, "Discount Date (Payment Schedule)"),
        ({"discount": 2.125}, "Discount (Payment Schedule)"),
        ({"discount": -2.0}, "Discount (Payment Schedule)"),
    ],
)
def test_skonto_that_cant_be_stated_is_refused_naming_its_row(
    changes: dict[str, object], field: str
) -> None:
    schedule = [schedule_row(**({"discount": 2.0, "discount_date": date(2026, 12, 8)} | changes))]
    with pytest.raises(MappingError) as refused:
        to_invoice(records(invoice={"payment_schedule": schedule}))
    assert (refused.value.term, refused.value.field, refused.value.row) == ("BT-20", field, 1)


def test_a_skonto_whose_last_day_has_passed_names_both_dates() -> None:
    # Drafted with Skonto, submitted after its discount date.
    schedule = [schedule_row(discount=2.0, discount_date=date(2026, 11, 27))]
    with pytest.raises(MappingError) as refused:
        to_invoice(records(invoice={"payment_schedule": schedule}))
    message = str(refused.value)
    assert "2026-11-27" in message
    assert "2026-11-28" in message
    assert "Skonto's last day has passed" in message
    # ERPNext fetches a cleared discount from the payment term again on save.
    assert "clear" not in message


def test_an_empty_discount_type_is_called_empty() -> None:
    schedule = [schedule_row(discount=2.0, discount_date=date(2026, 12, 8), discount_type=None)]
    with pytest.raises(MappingError, match=r"^Discount Type \(Payment Schedule\) is empty:"):
        to_invoice(records(invoice={"payment_schedule": schedule}))


def test_skonto_on_a_returns_grand_total_has_no_base_amount() -> None:
    # The grand total, -261.80, is the amount due, 261.80, as the credit note states it.
    schedule = [schedule_row(payment_amount=-261.8, discount=2.0, discount_date=date(2026, 12, 8))]
    invoice = to_invoice(
        records(
            invoice={
                "is_return": 1,
                "return_against": "ACC-SINV-2026-00000",
                "items": [
                    line(1, qty=-2.0, amount=-100.0, net_amount=-100.0),
                    line(2, qty=-1.5, uom="Hour", rate=80.0, amount=-120.0, net_amount=-120.0),
                ],
                "taxes": [tax(VAT_19, 19.0, -41.8)],
                "net_total": -220.0,
                "total_taxes_and_charges": -41.8,
                "base_total_taxes_and_charges": -41.8,
                "grand_total": -261.8,
                "payment_schedule": schedule,
            },
            returned_invoice={"posting_date": date(2026, 10, 30)},
        )
    )
    assert invoice.payment_terms == "Zahlbar innerhalb von 30 Tagen\n#SKONTO#TAGE=10#PROZENT=2.00#"


def test_skonto_without_a_posting_date_is_refused() -> None:
    schedule = [schedule_row(discount=2.0, discount_date=date(2026, 12, 8))]
    with pytest.raises(MappingError) as refused:
        to_invoice(records(invoice={"posting_date": None, "payment_schedule": schedule}))
    assert (refused.value.term, refused.value.field) == ("BT-20", "Posting Date")


# The cases refused (REQ-002-PRS-F011)


@pytest.mark.parametrize(
    ("changes", "field", "row"),
    [
        ({"invoice": {"is_debit_note": 1}}, "Adjustment Against", None),
        (
            {
                "invoice": {
                    "is_debit_note": 1,
                    "return_against": "ACC-SINV-2026-00000",
                    "items": [line(1, qty=0.0, rate=10.0, amount=10.0, net_amount=10.0)],
                },
                "line_codes": [codes()],
            },
            "Quantity",
            1,
        ),
        (
            {
                "invoice": {
                    "is_return": 1,
                    "items": [line(1, qty=0.0, rate=10.0, amount=-10.0, net_amount=-10.0)],
                },
                "line_codes": [codes()],
            },
            "Quantity",
            1,
        ),
        ({"invoice": {"is_cash_or_non_trade_discount": 1}}, "Is Cash or Non Trade Discount", None),
        ({"invoice": {"write_off_amount": 1.8}}, "Write Off Amount", None),
        ({"invoice": {"discount_amount": -10.0}}, "Additional Discount Amount", None),
        (
            {"invoice": {"taxes": [tax(VAT_19, 19.0, 41.8) | {"charge_type": "Actual"}]}},
            "Type",
            1,
        ),
        (
            {"invoice": {"taxes": [tax(VAT_19, 19.0, 41.8) | {"included_in_print_rate": 1}]}},
            "Is this Tax included in Basic Rate?",
            1,
        ),
        ({"line_codes": [codes(), codes("O")]}, "Items", 2),
    ],
)
def test_a_case_the_e_invoice_cant_state_is_refused_naming_its_field(
    changes: dict[str, Any], field: str, row: int | None
) -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(records(**changes))
    assert (refused.value.field, refused.value.row) == (field, row)
    assert refused.value.term is not None


def test_a_returns_additional_discount_is_no_surcharge() -> None:
    # ERPNext stores a return's additional discount negative, as its amounts.
    invoice = to_invoice(
        records(invoice={"is_return": 1, "discount_amount": -10.0, "payment_schedule": []})
    )
    assert invoice.type_code == "381"


# Tax number, register number, and invoices not subject to VAT (REQ-002-PRS-F017)

COMPANY = {
    "company_name": "Example GmbH",
    "email": "rechnung@example.com",
    "phone_no": "+49 30 1234567",
    "default_currency": "EUR",
}
NUMBERS = {TAX_NUMBER: "12/345/67890", "register_type": "HRB", "register_number": "12345"}
# A service to a business outside the EU, without tax rows.
NOT_SUBJECT: dict[str, object] = {
    "tax_id": "GB123456789",
    "taxes": [],
    "total_taxes_and_charges": 0.0,
    "base_total_taxes_and_charges": 0.0,
    "grand_total": 220.0,
}
NOT_SUBJECT_CODES = [
    codes("O", code="VATEX-EU-O", text="Not subject to VAT"),
    codes("O", unit="HUR", code="VATEX-EU-O", text="Not subject to VAT"),
]


def test_the_tax_number_is_stated_beside_the_vat_identifier() -> None:
    seller = to_invoice(records(company=COMPANY | {TAX_NUMBER: "12/345/67890"})).seller
    assert seller is not None
    assert (seller.vat_id, seller.tax_registration_id) == ("DE123456789", "12/345/67890")


def test_erpnext_germanys_register_number_is_stated_after_its_type() -> None:
    seller = to_invoice(records(company=COMPANY | NUMBERS)).seller
    assert seller is not None
    assert seller.legal_registration_id == Identifier(value="HRB 12345")
    typed = {"register_type": "HRB", "register_number": "HRB 12345"}
    seller = to_invoice(records(company=COMPANY | typed)).seller
    assert seller is not None
    assert seller.legal_registration_id == Identifier(value="HRB 12345")
    seller = to_invoice(records(company=COMPANY | {"register_number": "12345"})).seller
    assert seller is not None
    assert seller.legal_registration_id == Identifier(value="12345")
    seller = to_invoice(records()).seller
    assert seller is not None
    assert seller.legal_registration_id is None


def test_an_invoice_not_subject_to_vat_states_no_vat_identifier() -> None:
    invoice = to_invoice(
        records(company=COMPANY | NUMBERS, invoice=NOT_SUBJECT, line_codes=NOT_SUBJECT_CODES)
    )
    assert invoice.seller is not None
    assert invoice.buyer is not None
    assert invoice.seller.vat_id is None  # BT-31
    assert invoice.buyer.vat_id is None  # BT-48
    assert invoice.seller.tax_registration_id == "12/345/67890"  # BT-32
    assert invoice.seller.legal_registration_id == Identifier(value="HRB 12345")  # BT-30


@pytest.mark.parametrize(
    ("company", "field"),
    [
        ({"register_type": "HRB", "register_number": "12345"}, "Tax number (Company)"),
        ({TAX_NUMBER: "12/345/67890"}, "Register Number (Company)"),
    ],
)
def test_an_invoice_not_subject_to_vat_without_a_number_is_refused_naming_it(
    company: dict[str, object], field: str
) -> None:
    unnamed = records(company=COMPANY | company, invoice=NOT_SUBJECT, line_codes=NOT_SUBJECT_CODES)
    with pytest.raises(MappingError) as refused:
        check_seller_named(unnamed, to_invoice(unnamed))
    assert refused.value.field == field


def test_a_seller_identifier_another_app_adds_names_the_seller() -> None:
    unregistered = records(
        company=COMPANY | {TAX_NUMBER: "12/345/67890"},
        invoice=NOT_SUBJECT,
        line_codes=NOT_SUBJECT_CODES,
    )
    invoice = to_invoice(unregistered)
    assert invoice.seller is not None
    seller = dataclasses.replace(
        invoice.seller, identifiers=(Identifier(value="4000001000005", scheme="0088"),)
    )
    check_seller_named(unregistered, dataclasses.replace(invoice, seller=seller))  # BT-29
    # An invoice subject to VAT needs neither.
    check_seller_named(records(), to_invoice(records()))


def test_a_tax_id_beside_the_tax_number_that_isnt_a_vat_identifier_is_refused() -> None:
    company = COMPANY | {TAX_NUMBER: "12/345/67890"}
    with pytest.raises(MappingError) as refused:
        to_invoice(records(company=company, invoice={"company_tax_id": "DE123.456.789"}))
    assert (refused.value.term, refused.value.field) == ("BT-31", "Company Tax ID")
    # A field of the company, which whoever submits may only read.
    assert "an Accounts Manager" in refused.value.reason
    # The tax number in both fields, or none in Tax ID, is no conflict.
    for tax_id in ("12/345/67890", None):
        seller = to_invoice(records(company=company, invoice={"company_tax_id": tax_id})).seller
        assert seller is not None
        assert seller.tax_registration_id == "12/345/67890"


def test_a_number_that_isnt_text_is_named_among_the_terms_fields() -> None:
    with pytest.raises(MappingError) as refused:
        term_labels(records(company=COMPANY | {"register_number": 12345}))
    assert refused.value.field == "Register Number (Company)"


@pytest.mark.parametrize("categories", [("O", "G"), ("S", "K", "O")])
def test_lines_not_subject_to_vat_beside_others_are_refused_naming_the_row(
    categories: tuple[str, ...],
) -> None:
    items = [line(number) for number in range(1, len(categories) + 1)]
    with pytest.raises(MappingError) as refused:
        to_invoice(
            records(
                company=COMPANY | NUMBERS,
                invoice=NOT_SUBJECT | {"items": items, "net_total": 100.0 * len(items)},
                line_codes=[codes(category) for category in categories],
            )
        )
    assert (refused.value.field, refused.value.row) == ("Items", 2)


@pytest.mark.parametrize("profile", ["EN 16931", "XRechnung"])
def test_an_invoice_not_subject_to_vat_is_written_in_both_profiles(profile: str) -> None:
    invoice = to_invoice(
        records(
            profile=profile,
            company=COMPANY | NUMBERS,
            invoice=NOT_SUBJECT,
            line_codes=NOT_SUBJECT_CODES,
        )
    )
    assert write_cii(invoice, timeout=60).startswith(b"<?xml")


# Written by Haflinger


@pytest.mark.parametrize("profile", ["EN 16931", "XRechnung"])
def test_the_invoice_with_skonto_is_written_in_both_profiles(profile: str) -> None:
    schedule = [schedule_row(discount=2.0, discount_date=date(2026, 12, 8))]
    invoice = to_invoice(records(profile=profile, invoice={"payment_schedule": schedule}))
    assert write_cii(invoice, timeout=60).startswith(b"<?xml")


# The fields the terms come from, for the findings (REQ-001-PRS-F004)


def test_a_group_partly_from_an_item_template_names_no_own_reason() -> None:
    values = {
        "items": [line(1), line(2)],
        "taxes": [tax(VAT_19, 0.0, 0.0)],
        "net_total": 200.0,
        "total_taxes_and_charges": 0.0,
        "base_total_taxes_and_charges": 0.0,
        "grand_total": 200.0,
        "tax_exemption_reason": "Steuerfrei nach § 4 Nr. 14 UStG",
    }
    mixed = records(invoice=values, line_codes=[codes("E"), codes("E", item_template=True)])
    (group,) = to_invoice(mixed).vat_breakdown
    # The group doesn't take the invoice's text, so a finding on BT-120 names no field of it.
    assert group.exemption_reason is None
    # Where its reason would come from: both templates, not the invoice's text.
    assert term_labels(mixed)["BT-120"] == (
        "Sales Taxes and Charges Template or Item Tax Template (Sales Invoice Item)"
    )
    # Beside a group from an item tax template, the exempt group from the invoice's template does.
    two = records(
        invoice={
            **values,
            "items": [line(1), line(2, item_tax_rate=f'{{"{VAT_19}": 19.0}}')],
            "taxes": [tax(VAT_19, 0.0, 19.0)],
            "total_taxes_and_charges": 19.0,
            "base_total_taxes_and_charges": 19.0,
            "grand_total": 219.0,
        },
        line_codes=[codes("E"), codes("S", item_template=True)],
    )
    assert [group.exemption_reason for group in to_invoice(two).vat_breakdown] == [
        "Steuerfrei nach § 4 Nr. 14 UStG",
        None,
    ]
    assert term_labels(two)["BT-120"] == "Tax Exemption Reason"


def test_each_term_names_the_field_the_mapping_filled_it_from() -> None:
    labels = term_labels(records())
    assert labels["BT-2"] == "Posting Date"
    assert "BT-120" not in labels
    # Only where a group states the invoice's text: one whose lines take their category from the
    # invoice's taxes and charges template, with or without a code.
    by_item = [codes(item_template=True), codes(unit="HUR", item_template=True)]
    unstated = records(invoice={"tax_exemption_reason": "Steuerfrei"}, line_codes=by_item)
    assert "BT-120" not in term_labels(unstated)
    for exempt in (codes("E", code="VATEX-EU-132-1I", text="Exempt"), codes("G")):
        stated = records(
            invoice={"tax_exemption_reason": "Steuerfrei"}, line_codes=[exempt, exempt]
        )
        assert term_labels(stated)["BT-120"] == "Tax Exemption Reason"
    assert labels["BT-10"] == "Buyer reference"
    assert labels["BT-31"] == labels["BT-32"] == "Company Tax ID"
    assert labels["BT-72"] == "Delivery date"
    assert labels["BT-110"] == "Total Taxes and Charges"
    assert labels["BT-84"] == "IBAN (Bank Account)"
    # An address's fields, by the invoice's field that names the address.
    assert labels["BT-38"] == "Postal Code (Company Address Name)"
    assert labels["BT-53"] == "Postal Code (Customer Address)"
    assert labels["BT-55"] == "Country (Customer Address)"
    # A line's, without a row, which a finding doesn't name.
    assert labels["BT-129"] == "Quantity (Sales Invoice Item)"
    assert labels["BT-130"] == "UOM (Sales Invoice Item)"


def test_a_term_worked_out_rather_than_read_names_no_field() -> None:
    labels = term_labels(records())
    # BT-152 names the line's Item Tax Template, where a line's rate is to be corrected.
    for term in ("BT-1", "BT-83", "BT-106", "BT-112", "BT-114", "BT-115", "BT-117"):
        assert term not in labels, term


def test_the_seller_contact_names_where_it_comes_from() -> None:
    with_contact = term_labels(records())
    assert (with_contact["BT-41"], with_contact["BT-43"]) == (
        "Full Name (Contact)",
        "Email Address (Contact)",
    )
    without = term_labels(records(invoice={"company_contact_person": None}))
    assert (without["BT-41"], without["BT-43"]) == ("Full Name (User)", "Email (Company)")
    administrator = term_labels(
        records(invoice={"company_contact_person": None}, submitted_by=None)
    )
    assert administrator["BT-41"] == "Company"


def test_the_buyers_electronic_address_names_where_it_comes_from() -> None:
    def bt_49(**changes: object) -> str:
        return term_labels(records(**changes))["BT-49"]

    billing = "Email Address (Customer Address)"
    assert bt_49(customer_address=billed_to("eingang@example.com")) == billing
    assert bt_49() == "Email Id (Customer)"
    contact = {"email_id": "zentrale@example.com"}
    assert bt_49(customer_contact=contact) == "Email IDs (Customer Primary Contact)"
    # None: the billing address's field, which takes one, also beside a contact person.
    assert bt_49(customer={"email_id": None}) == billing
    assert bt_49(customer_contact={"email_id": None}, buyer_contact=contact) == billing
    # Without a customer address: the invoice's field.
    assert bt_49(invoice={"customer_address": None}, customer={"email_id": None}) == (
        "Customer Address"
    )


def test_the_deliver_to_address_names_where_it_comes_from() -> None:
    # The shipping address is the customer address: no deliver-to address.
    assert "BT-78" not in term_labels(records())
    other = term_labels(records(invoice={"shipping_address_name": "Example AG-Lager"}))
    assert other["BT-78"] == "Postal Code (Shipping Address Name)"
    # An intra-community supply takes the customer address.
    supply = term_labels(records(line_codes=[codes("K"), codes("K", unit="HUR")]))
    assert supply["BT-78"] == "Postal Code (Customer Address)"


def grand_total_discount(**changes: Any) -> Records:
    """A line of 249.50 at 19 % less 2 % of the grand total, as ERPNext stores it: the net total
    and taxes a cent above the grand total, which it keeps at 296.905 less 5.94."""
    invoice: dict[str, object] = {
        "items": [line(1, qty=1.0, rate=249.5, amount=249.5, net_amount=244.51)],
        "taxes": [tax(VAT_19, 19.0, 46.46)],
        "net_total": 244.51,
        "total_taxes_and_charges": 46.46,
        "base_total_taxes_and_charges": 46.46,
        "grand_total": 290.96,
        "discount_amount": 5.94,
    }
    invoice.update(changes.pop("invoice", {}))
    return records(invoice=invoice, line_codes=[codes()], **changes)


def test_a_discount_on_the_grand_total_leaves_its_cent_in_the_rounding_amount() -> None:
    totals = to_invoice(grand_total_discount()).totals
    assert totals is not None
    assert str(totals.total_without_vat) == "244.51"  # BT-109
    assert str(totals.vat_total) == "46.46"  # BT-110
    assert str(totals.total_with_vat) == "290.97"  # BT-112, as BR-CO-15 asks
    assert str(totals.rounding_amount) == "-0.01"  # BT-114
    assert str(totals.amount_due) == "290.96"  # BT-115, as ERPNext books it


def test_skonto_on_a_grand_total_discount_has_no_base_amount() -> None:
    # The amount due is the grand total ERPNext takes the percentage of.
    schedule = [schedule_row(payment_amount=290.96, discount=2.0, discount_date=date(2026, 12, 8))]
    terms = to_invoice(grand_total_discount(invoice={"payment_schedule": schedule})).payment_terms
    assert terms == "Zahlbar innerhalb von 30 Tagen\n#SKONTO#TAGE=10#PROZENT=2.00#"


def three_places() -> dict[str, dict[str, int]]:
    """The precisions of a site whose currency precision is 3: every amount field's."""
    amounts = {"net_total", "total_taxes_and_charges", "base_total_taxes_and_charges"}
    amounts |= {"grand_total", "rounding_adjustment", "paid_amount", "change_amount"}
    amounts |= {"write_off_amount", "discount_amount"}
    return PRECISIONS | {
        "invoice": {name: 3 if name in amounts else p for name, p in PRECISIONS["invoice"].items()},
        "items": PRECISIONS["items"] | {"rate": 3, "amount": 3, "net_amount": 3},
        "payments": {"amount": 3},
        "advances": {"allocated_amount": 3},
    }


def test_amounts_of_three_places_are_stated_with_two() -> None:
    invoice = to_invoice(records(precisions=three_places()))
    assert invoice.totals is not None
    assert str(invoice.totals.total_with_vat) == "261.80"  # BT-112
    assert str(invoice.lines[0].net_amount) == "100.00"  # BT-131
    # A price keeps its field's places.
    assert str(invoice.lines[0].net_price) == "50.000"  # BT-146


def test_an_amount_with_a_third_place_is_refused() -> None:
    items = [line(1, qty=1.0, rate=261.805, amount=261.805, net_amount=261.805)]
    with pytest.raises(MappingError) as refused:
        to_invoice(
            records(precisions=three_places(), invoice={"items": items}, line_codes=[codes()])
        )
    assert (refused.value.term, refused.value.field, refused.value.row) == (
        "BT-131",
        "Amount",
        1,
    )
    assert "2 decimal places (261.805)" in str(refused.value)


def test_a_grand_total_with_a_third_place_is_refused_naming_it() -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(records(precisions=three_places(), invoice={"grand_total": 261.805}))
    assert (refused.value.term, refused.value.field) == ("BT-115", "Grand Total")


def test_an_advance_converted_to_a_third_place_is_refused() -> None:
    # 100.00 EUR at 1.5 is 66.667 USD at three places, which an e-invoice can't state.
    invoice = {
        "currency": "USD",
        "conversion_rate": 1.5,
        "party_account_currency": "EUR",
        "advances": [{"allocated_amount": 100.0}],
    }
    with pytest.raises(MappingError) as refused:
        to_invoice(records(precisions=three_places(), invoice=invoice))
    assert (refused.value.term, refused.value.field) == (
        "BT-113",
        "Allocated amount (Sales Invoice Advance)",
    )
    assert "66.667" in str(refused.value)


def test_an_allocated_amount_erpnext_left_unrounded_is_taken_as_it_keeps_it() -> None:
    advances = [{"allocated_amount": 190.19999999999993}]
    totals = to_invoice(records(invoice={"advances": advances})).totals
    assert totals is not None
    assert str(totals.prepaid_amount) == "190.20"  # BT-113


def reduced(number: int, **changes: object) -> dict[str, object]:
    """A line of 17.50 at 7 %, whose tax is 1.225."""
    values: dict[str, object] = {
        "qty": 1.0,
        "rate": 17.5,
        "amount": 17.5,
        "net_amount": 17.5,
        "item_tax_template": "Reduced - EX",
        "item_tax_rate": f'{{"{VAT_19}": 7.0}}',
    }
    return line(number, **(values | changes))


def half_cent(**changes: Any) -> Records:
    """Lines of 100.00 at 19 % and 17.50 at 7 %, whose tax at 7 % is 1.225."""
    invoice: dict[str, object] = {
        "items": [line(1), reduced(2)],
        "net_total": 117.5,
    }
    invoice.update(changes.pop("invoice", {}))
    return records(invoice=invoice, **changes)


def vat_per_rate(invoice: Invoice) -> tuple[str, str]:
    """BT-117 at 19 % and at 7 %."""
    amounts = {group.rate: str(group.tax_amount) for group in invoice.vat_breakdown}
    return amounts[Decimal(19)], amounts[Decimal(7)]


def taxes(total: float) -> dict[str, float]:
    return {"total_taxes_and_charges": total, "base_total_taxes_and_charges": total}


@pytest.mark.parametrize(
    ("rounding", "expected"),
    [
        ("Banker's Rounding", "1.22"),
        ("Commercial Rounding", "1.23"),
        # Frappe's default, which rounds an exact half up.
        ("Banker's Rounding (legacy)", "1.23"),
    ],
)
def test_vat_per_rate_is_rounded_as_the_site_rounds_a_tax_row(rounding: str, expected: str) -> None:
    # 17.50 at 7 % is 1.225, which ERPNext's tax row rounds by the site's method.
    total = 19 + float(expected)
    invoice = to_invoice(
        half_cent(invoice=taxes(total) | {"grand_total": 117.5 + total}, rounding=rounding)
    )
    assert vat_per_rate(invoice) == ("19.00", expected)


def test_a_returns_vat_per_rate_is_rounded_as_erpnext_rounds_its_negative_tax_row() -> None:
    # The legacy method rounds ERPNext's -1.225 up, to -1.22.
    items = [
        line(1, qty=-2.0, amount=-100.0, net_amount=-100.0),
        reduced(2, qty=-1.0, amount=-17.5, net_amount=-17.5),
    ]
    invoice = to_invoice(
        records(
            invoice=taxes(-20.22)
            | {
                "is_return": 1,
                "return_against": "ACC-SINV-2026-00000",
                "items": items,
                "net_total": -117.5,
                "grand_total": -137.72,
                "payment_schedule": None,
            },
            returned_invoice={"posting_date": date(2026, 10, 30)},
            rounding="Banker's Rounding (legacy)",
        )
    )
    assert vat_per_rate(invoice) == ("19.00", "1.22")


@pytest.mark.parametrize(("row_wise", "expected"), [(True, "2.46"), (False, "2.45")])
def test_vat_per_rate_is_rounded_line_by_line_where_erpnext_rounds_so(
    row_wise: bool, expected: str
) -> None:
    # Two lines of 17.50 at 7 %: 1.23 each, line by line; 2.45 together.
    total = 19 + float(expected)
    items = [line(1), reduced(2), reduced(3)]
    invoice = to_invoice(
        half_cent(
            invoice=taxes(total) | {"items": items, "net_total": 135.0, "grand_total": 135 + total},
            line_codes=[codes(), codes(), codes()],
            round_row_wise=row_wise,
        )
    )
    assert vat_per_rate(invoice) == ("19.00", expected)


def test_an_address_and_a_lines_vat_rate_name_the_field_to_correct() -> None:
    labels, targets = term_labels(records()), term_targets(named_records())
    assert (labels["BG-5"], labels["BG-8"]) == ("Company Address Name", "Customer Address")
    assert targets["BG-8"] == Target("Sales Invoice", NUMBER, "customer_address")
    # A field of an address the invoice doesn't name: the invoice's field that names one.
    without = records(invoice={"customer_address": None}, customer_address=None)
    assert term_labels(without)["BT-55"] == "Customer Address"
    # A line's VAT rate, which comes from the line's Item Tax Template and the tax rows.
    assert labels["BT-152"] == "Item Tax Template"
    assert targets["BT-152"] == Target("Sales Invoice", NUMBER, "items")


def test_a_label_translated_with_white_space_around_it_is_said_without() -> None:
    # As ERPNext's German "Ist Skonto bzw. kein Handelsrabatt " for "Is Cash or Non Trade
    # Discount".
    def translate(text: str) -> str:
        german = {
            "Is Cash or Non Trade Discount": "Ist Skonto bzw. kein Handelsrabatt ",
            "Customer Address": " Kundenadresse ",
        }
        return german.get(text, text)

    refusal = MappingError("{0} is ticked", Text("Is Cash or Non Trade Discount"))
    assert refusal.said(translate) == "Ist Skonto bzw. kein Handelsrabatt is ticked"
    assert term_labels(records(), translate)["BG-8"] == "Kundenadresse"
