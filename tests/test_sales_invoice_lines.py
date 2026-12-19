"""The lines of the sales invoice mapped (REQ-002-PRS-F021)."""

from decimal import Decimal

import pytest

from haflinger_saddle.mapping.errors import MappingError
from haflinger_saddle.mapping.sales_invoice import (
    to_invoice,
)
from tests.sales_records import VAT_19, codes, line, records, tax


# REQ-002-D062: BG-25, BT-126, BT-129, BT-130, BT-131, BT-146, BT-151, BT-152, BT-153, BT-154,
# BT-155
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


# REQ-002-D064
def test_a_description_is_plain_text_with_its_paragraphs_and_line_breaks() -> None:
    description = "<p>Repair &amp; service</p><p>Heater<br>Model 2</p>"
    invoice = to_invoice(
        records(invoice={"items": [line(1, description=description)]}, line_codes=[codes()])
    )
    assert invoice.lines[0].item_description == "Repair & service\nHeater\nModel 2"  # BT-154


VAT_7 = "1771 - Umsatzsteuer 7 % - EX"


# REQ-002-D062: BT-152
def test_a_lines_rate_is_the_sum_of_the_tax_rows_rates() -> None:
    invoice = to_invoice(
        records(invoice={"taxes": [tax(VAT_19, 10.0, 22.0), tax(VAT_7, 9.0, 19.8)]})
    )
    assert {line.vat_rate for line in invoice.lines} == {Decimal(19)}  # BT-152


# REQ-002-D062: BT-152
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


# REQ-002-D062: BT-154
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


# REQ-002-D063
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
