"""The seller, the buyer and the delivery of the sales invoice mapped (REQ-002-PRS-F019), and its
tax and register numbers and invoices not subject to VAT (REQ-002-PRS-F017)."""

import dataclasses
from datetime import date

import pytest
from haflinger import (
    Contact,
    Identifier,
    write_cii,
)

from haflinger_saddle.mapping.errors import MappingError
from haflinger_saddle.mapping.sales_invoice import (
    TAX_NUMBER,
    check_seller_named,
    term_labels,
    to_invoice,
)
from tests.sales_records import (
    COMPANY,
    VAT_19,
    address,
    billed_to,
    codes,
    default_lines,
    line,
    records,
    referenced,
    tax,
)

# The seller


# REQ-002-D053
# REQ-002-D052: BG-4, BG-5, BT-31, BT-32, BT-34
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


# REQ-002-D053
def test_a_company_tax_id_that_isnt_a_vat_identifier_is_its_tax_number() -> None:
    seller = to_invoice(records(invoice={"company_tax_id": "12/345/67890"})).seller
    assert seller is not None
    assert seller.vat_id is None  # BT-31
    assert seller.tax_registration_id == "12/345/67890"  # BT-32, as stored


# REQ-002-D054
# REQ-002-D052: BG-6, BT-41, BT-42, BT-43
def test_the_company_contact_person_is_the_sellers_contact() -> None:
    seller = to_invoice(records()).seller
    assert seller is not None
    assert seller.contact == Contact(  # BG-6
        point="Erika Mustermann",  # BT-41
        telephone="+49 30 7654321",  # BT-42
        email="erika.mustermann@example.com",  # BT-43
    )


# REQ-002-D052: BT-42
def test_a_contact_person_without_a_phone_gives_their_mobile_number() -> None:
    # XRechnung requires the seller contact's phone (BR-DE-6).
    contact = {"full_name": "Erika Mustermann", "phone": None, "mobile_no": "+49 170 1234567"}
    changed = records(company_contact=contact)
    seller = to_invoice(changed).seller
    assert seller is not None
    assert seller.contact is not None
    assert seller.contact.telephone == "+49 170 1234567"  # BT-42
    assert term_labels(changed)["BT-42"] == "Mobile No (Contact)"


# REQ-002-D052: BT-42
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


# REQ-002-D052: BT-42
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


# REQ-002-D052: BT-43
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


# REQ-002-D054
def test_without_a_contact_person_the_submitting_user_is_the_sellers_contact() -> None:
    # The contact handed over doesn't count where the invoice names none.
    seller = to_invoice(records(invoice={"company_contact_person": None})).seller
    assert seller is not None
    assert seller.contact == Contact(
        point="Max Mustermann", telephone="+49 30 1234567", email="rechnung@example.com"
    )


# REQ-002-D054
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


# REQ-002-D052: BG-5, BG-8
def test_an_address_the_invoice_doesnt_name_isnt_taken() -> None:
    invoice = to_invoice(records(invoice={"company_address": None, "customer_address": None}))
    assert invoice.seller is not None
    assert invoice.buyer is not None
    assert invoice.seller.address_line_1 is None  # BG-5
    assert invoice.buyer.address_line_1 is None  # BG-8


# The buyer


# REQ-002-D052: BG-7, BG-8, BT-48, BT-49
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


# REQ-002-D053
def test_a_customer_tax_id_that_isnt_a_vat_identifier_gives_no_vat_identifier() -> None:
    buyer = to_invoice(records(invoice={"tax_id": "12/345/67890"})).buyer
    assert buyer is not None
    assert buyer.vat_id is None  # BT-48


# REQ-002-D057
# REQ-002-D052: BT-49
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


# REQ-002-D058
# REQ-002-D052: BG-9, BT-56, BT-57, BT-58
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


# REQ-002-D051, REQ-002-D056
# REQ-002-D046: BT-14
# REQ-002-D052: BT-29, BT-46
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


# REQ-002-D051, REQ-002-D056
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


# REQ-002-D051
@pytest.mark.parametrize("profile", ["EN 16931", "XRechnung"])
def test_the_references_are_written_in_both_profiles(profile: str) -> None:
    written = write_cii(to_invoice(referenced(profile=profile)), timeout=60)
    for reference in (b"SAL-ORD-2026-00001", b"L-4711", b"CUST-2026-00001"):
        assert reference in written
    assert b"PROJ-0001" not in written


# Delivery


# REQ-002-D034, REQ-002-D035
# REQ-002-D052: BT-72, BG-15
def test_the_delivery_date() -> None:
    delivery = to_invoice(records()).delivery
    assert delivery is not None
    assert delivery.date == date(2026, 11, 25)  # BT-72
    # The shipping address is the customer address: no deliver-to address.
    assert delivery.address_line_1 is None


SHIPPING_ADDRESS = {
    "address_line1": "Lagerstraße 3",
    "city": "Graz",
    "pincode": "8010",
    "country": "Austria",
}


# REQ-002-D052: BG-15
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


# REQ-002-D055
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


# Tax number, register number, and invoices not subject to VAT (REQ-002-PRS-F017)


# REQ-002-D106
def test_the_tax_number_is_stated_beside_the_vat_identifier() -> None:
    seller = to_invoice(records(company=COMPANY | {TAX_NUMBER: "12/345/67890"})).seller
    assert seller is not None
    assert (seller.vat_id, seller.tax_registration_id) == ("DE123456789", "12/345/67890")


NUMBERS = {TAX_NUMBER: "12/345/67890", "register_type": "HRB", "register_number": "12345"}


# REQ-002-D107
# REQ-002-D052: BT-30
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


# REQ-002-D109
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


# REQ-002-D110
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


# REQ-002-D110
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


# REQ-002-D108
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


# REQ-002-D111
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


# REQ-002-D112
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
