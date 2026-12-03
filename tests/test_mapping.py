"""The sales invoice mapped (REQ-002-PRS-F010): the header, the parties, the lines, VAT, the
additional discount and the totals, each term from its stored value or derivation, and empty
where that is empty (REQ-001-PRS-F001); numbers as ERPNext keeps them (REQ-001-PRS-NF001)."""

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest
from haflinger import TARGET_PROFILES, AllowanceCharge, Contact, Identifier, PrecedingInvoice

from haflinger_saddle.mapping.errors import MappingError
from haflinger_saddle.mapping.sales_invoice import (
    BUYER_REFERENCE,
    DELIVERY_DATE,
    AddressRecord,
    LineCodes,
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


VAT_19 = "1776 - Umsatzsteuer 19 % - EX"
VAT_7 = "1771 - Umsatzsteuer 7 % - EX"
# The precisions of the fields read, as ERPNext's `precision()` gives them: currency fields of
# two places, floats of three, the exchange rate of nine.
PRECISIONS = {
    "invoice": {
        "net_total": 2,
        "total_taxes_and_charges": 2,
        "base_total_taxes_and_charges": 2,
        "grand_total": 2,
        "rounding_adjustment": 2,
        "total_advance": 2,
        "paid_amount": 2,
        "change_amount": 2,
        "conversion_rate": 9,
    },
    "items": {"qty": 3, "rate": 2, "amount": 2, "net_amount": 2},
    "taxes": {"rate": 3},
}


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


def codes(category: str = "S", unit: str = "C62", **reason: str) -> LineCodes:
    """What the Frappe layer looks up for a line (REQ-001-PRS-F002, REQ-001-PRS-F003)."""
    return LineCodes(
        unit_code=unit,
        vat_category=category,
        exemption_reason_code=reason.get("code"),
        exemption_reason=reason.get("text"),
    )


def tax(account: str, rate: float, amount: float) -> dict[str, object]:
    return {
        "charge_type": "On Net Total",
        "account_head": account,
        "rate": rate,
        "tax_amount": amount,
    }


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
        "returned_invoice": None,
        "line_codes": [codes(), codes(unit="HUR")],
        "precisions": PRECISIONS,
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
    totals = to_invoice(records(invoice={"total_advance": 100.0})).totals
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
                "base_total_taxes_and_charges": 37.62,
                # The receivable account is in euros, and so is the advance: 90 EUR, 100 USD.
                "party_account_currency": "EUR",
                "total_advance": 90.0,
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


def test_an_advance_in_another_currency_without_an_exchange_rate_is_refused() -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(
            records(
                invoice={
                    "currency": "USD",
                    "conversion_rate": 0.0,
                    "party_account_currency": "EUR",
                    "total_advance": 90.0,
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
