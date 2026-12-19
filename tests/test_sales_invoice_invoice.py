"""The sales invoice mapped (REQ-002-PRS-F010): its own terms and references, its values as ERPNext
stores them, empty where they are empty (REQ-001-PRS-F001), the returns, and the cases refused
(REQ-002-PRS-F011)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest
from haflinger import (
    TARGET_PROFILES,
    PrecedingInvoice,
)

from haflinger_saddle.mapping.errors import MappingError
from haflinger_saddle.mapping.sales_invoice import (
    BUYER_REFERENCE,
    DELIVERY_DATE,
    NUMBER_FIELDS,
    to_invoice,
)
from tests.sales_records import PRECISIONS, VAT_19, codes, line, records, tax

# The invoice


EN16931 = "urn:cen.eu:en16931:2017"
XRECHNUNG = "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0"


def test_the_profiles_are_haflingers() -> None:
    # Haflinger writes EXTENDED too since 0.7; the app offers these two (REQ-002-PRS-F001).
    assert {EN16931, XRECHNUNG} <= set(TARGET_PROFILES)


def test_the_precisions_cover_the_number_fields() -> None:
    assert {table: set(fields) for table, fields in NUMBER_FIELDS.items()} == {
        table: set(fields) for table, fields in PRECISIONS.items()
    }


# REQ-001-D001
# REQ-002-D046: BT-1, BT-2, BT-3, BT-5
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


# REQ-002-D047
# REQ-002-D046: BT-3, BT-25, BT-26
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


# REQ-002-D048
# REQ-002-D046: BT-3, BT-25, BT-26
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


# REQ-002-D041, REQ-002-D042
# REQ-002-D046: BT-10, BT-13
def test_the_buyer_reference_and_purchase_order() -> None:
    invoice = to_invoice(records())
    assert invoice.buyer_reference == "04011000-12345-67"  # BT-10
    assert invoice.purchase_order_reference == "PO-4711"  # BT-13


# REQ-002-D002
# REQ-002-D046: BT-23, BT-24
def test_en_16931_names_its_profile_and_no_business_process() -> None:
    invoice = to_invoice(records(profile="EN 16931"))
    assert invoice.specification_id == EN16931  # BT-24
    assert invoice.business_process is None  # BT-23


PEPPOL_BILLING = "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0"


# REQ-002-D001
# REQ-002-D046: BT-23, BT-24
def test_xrechnung_names_its_profile_and_peppols_business_process() -> None:
    invoice = to_invoice(records(profile="XRechnung"))
    assert invoice.specification_id == XRECHNUNG  # BT-24
    assert invoice.business_process == PEPPOL_BILLING  # BT-23


def test_a_profile_without_an_e_invoice_is_refused() -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(records(profile="None"))
    assert (refused.value.term, refused.value.field) == ("BT-24", "E-invoice profile")


# The invoicing period


# REQ-002-D037
# REQ-002-D052: BG-14
def test_from_date_and_to_date_give_the_invoicing_period() -> None:
    invoice = to_invoice(
        records(invoice={"from_date": date(2026, 11, 1), "to_date": date(2026, 11, 30)})
    )
    assert invoice.invoicing_period is not None
    assert (invoice.invoicing_period.start, invoice.invoicing_period.end) == (  # BT-73, BT-74
        date(2026, 11, 1),
        date(2026, 11, 30),
    )


# REQ-002-D038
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


# REQ-002-D037
def test_from_date_alone_gives_no_invoicing_period() -> None:
    invoice = to_invoice(records(invoice={"from_date": date(2026, 11, 1)}))
    assert invoice.invoicing_period is None  # BG-14


# Empty values (REQ-001-PRS-F001)


# REQ-001-D001
# REQ-002-D036
# REQ-002-D046: BT-1, BT-2, BT-5, BT-10, BT-13
# REQ-002-D052: BG-4, BG-5, BG-6, BT-31, BT-32, BT-34, BG-7, BG-8, BT-48, BT-49, BT-72, BG-15
# REQ-002-D059: BT-9, BT-20, BT-81, BT-83, BT-84, BT-86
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


# Returns


# REQ-002-D047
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


# The cases refused (REQ-002-PRS-F011)


# REQ-002-D076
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
