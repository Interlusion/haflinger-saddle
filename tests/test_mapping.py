"""The sales invoice mapped (REQ-002-PRS-F010): the header and the parties, each term from its
stored value or derivation, and empty where that is empty (REQ-001-PRS-F001)."""

from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

import pytest
from haflinger import TARGET_PROFILES, Contact, Identifier, PrecedingInvoice

from haflinger_saddle.mapping.errors import MappingError
from haflinger_saddle.mapping.sales_invoice import (
    BUYER_REFERENCE,
    DELIVERY_DATE,
    AddressRecord,
    Records,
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


def records(**changes: Any) -> Records:
    """A sales invoice and the records it reads, as the Frappe layer hands them over: each
    document as `as_dict()` gives it. `invoice` in `changes` changes the invoice's fields."""
    invoice: dict[str, object] = {
        "name": "ACC-SINV-2026-00001",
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
    }
    invoice.update(changes.pop("invoice", {}))
    values: dict[str, Any] = {
        "invoice": invoice,
        "profile": "EN 16931",
        "company": {
            "company_name": "Example GmbH",
            "email": "rechnung@example.com",
            "phone_no": "+49 30 1234567",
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
        "returned_invoice": None,
    }
    values.update(changes)
    return Records(**values)


def test_the_profiles_are_haflingers() -> None:
    assert {EN16931, XRECHNUNG} == set(TARGET_PROFILES)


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


def test_a_returned_invoice_without_a_date_is_refused_naming_it() -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(
            records(
                invoice={"is_return": 1, "return_against": "ACC-SINV-2026-00000"},
                returned_invoice={"posting_date": "bad"},
            )
        )
    assert (refused.value.term, refused.value.field) == (
        "BT-26",
        "Posting Date of ACC-SINV-2026-00000",
    )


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


def test_without_a_contact_person_the_submitting_user_is_the_sellers_contact() -> None:
    # The contact handed over doesn't count where the invoice names none.
    seller = to_invoice(records(invoice={"company_contact_person": None})).seller
    assert seller is not None
    assert seller.contact == Contact(
        point="Max Mustermann", telephone="+49 30 1234567", email="rechnung@example.com"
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
    # BT-49: the invoice's contact e-mail.
    assert buyer.electronic_address == Identifier(value="einkauf@example.com", scheme="EM")


def test_a_customer_tax_id_that_isnt_a_vat_identifier_gives_no_vat_identifier() -> None:
    buyer = to_invoice(records(invoice={"tax_id": "12/345/67890"})).buyer
    assert buyer is not None
    assert buyer.vat_id is None  # BT-48


def test_without_a_contact_e_mail_the_customers_is_the_buyers_electronic_address() -> None:
    buyer = to_invoice(records(invoice={"contact_email": ""})).buyer
    assert buyer is not None
    assert buyer.electronic_address == Identifier(value="info@example.com", scheme="EM")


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


def test_from_date_and_to_date_give_the_invoicing_period() -> None:
    invoice = to_invoice(
        records(invoice={"from_date": date(2026, 11, 1), "to_date": date(2026, 11, 30)})
    )
    assert invoice.invoicing_period is not None
    assert (invoice.invoicing_period.start, invoice.invoicing_period.end) == (  # BT-73, BT-74
        date(2026, 11, 1),
        date(2026, 11, 30),
    )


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
                "contact_email": None,
                DELIVERY_DATE: None,
            },
            company={"company_name": None, "email": "", "phone_no": None},
            company_address=None,
            customer_address=None,
            shipping_address=None,
            company_contact=None,
            submitted_by=None,
            customer={"email_id": None},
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
