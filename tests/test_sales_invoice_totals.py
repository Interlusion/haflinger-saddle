"""The VAT breakdown, the additional discount and the totals of the sales invoice mapped
(REQ-002-PRS-F022), as ERPNext rounds and keeps them (REQ-001-PRS-NF001)."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from haflinger import (
    AllowanceCharge,
    Invoice,
)

from haflinger_saddle.mapping.errors import MappingError
from haflinger_saddle.mapping.sales_invoice import (
    Records,
    to_invoice,
)
from tests.sales_records import (
    PRECISIONS,
    VAT_19,
    codes,
    grand_total_discount,
    line,
    records,
    reduced,
    tax,
)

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


# REQ-002-D065: BG-23, BT-116, BT-117, BT-119
def test_the_vat_breakdown_has_one_group_per_category_and_rate() -> None:
    breakdown = {
        (group.category_code, group.rate): group for group in to_invoice(two_rates()).vat_breakdown
    }
    standard, reduced = breakdown[("S", Decimal(19))], breakdown[("S", Decimal(7))]
    assert str(standard.taxable_amount) == "100.05"  # BT-116
    assert str(reduced.taxable_amount) == "10.05"
    # BT-117: 19 % of 100.05 is 19.0095, so 19.01; 7 % of 10.05 is 0.7035, so 0.70.
    assert (str(standard.tax_amount), str(reduced.tax_amount)) == ("19.01", "0.70")


# REQ-002-D067
def test_the_largest_group_takes_the_difference_to_erpnexts_total_taxes() -> None:
    # ERPNext's taxes, summed line by line, come to one cent more.
    invoice = to_invoice(
        two_rates(invoice={"total_taxes_and_charges": 19.72, "grand_total": 129.82})
    )
    amounts = {group.rate: group.tax_amount for group in invoice.vat_breakdown}
    assert (str(amounts[Decimal(19)]), str(amounts[Decimal(7)])) == ("19.02", "0.70")
    assert invoice.totals is not None
    assert sum(amount for amount in amounts.values() if amount) == invoice.totals.vat_total


# REQ-002-D067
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


# REQ-001-D017
# REQ-002-D065: BT-119, BT-120, BT-121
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


# REQ-001-D018
# REQ-002-D073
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


# REQ-002-D070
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


# REQ-002-D070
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


# REQ-002-D071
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


# The additional discount


# REQ-001-D022
# REQ-002-D066
# REQ-002-D065: BG-20, BT-92, BT-95, BT-96, BT-98, BT-107, BT-109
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


# REQ-002-D069
def test_a_discount_on_the_grand_total_leaves_its_cent_in_the_rounding_amount() -> None:
    totals = to_invoice(grand_total_discount()).totals
    assert totals is not None
    assert str(totals.total_without_vat) == "244.51"  # BT-109
    assert str(totals.vat_total) == "46.46"  # BT-110
    assert str(totals.total_with_vat) == "290.97"  # BT-112, as BR-CO-15 asks
    assert str(totals.rounding_amount) == "-0.01"  # BT-114
    assert str(totals.amount_due) == "290.96"  # BT-115, as ERPNext books it


# The totals


# REQ-002-D068
# REQ-002-D065: BG-22, BT-106, BT-107, BT-109, BT-110, BT-112, BT-113, BT-114, BT-115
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


# REQ-002-D065: BT-114, BT-115
def test_a_rounding_adjustment_is_added_to_the_amount_due() -> None:
    totals = to_invoice(records(invoice={"rounding_adjustment": 0.2})).totals
    assert totals is not None
    assert str(totals.rounding_amount) == "0.20"  # BT-114
    assert str(totals.amount_due) == "262.00"  # BT-115


# REQ-002-D072
# REQ-002-D065: BT-113, BT-115
def test_an_advance_is_paid_already() -> None:
    # As allocated; ERPNext's "Total Advance" lags behind on an invoice submitted in one step.
    advances = [{"allocated_amount": 60.0}, {"allocated_amount": 40.0}]
    totals = to_invoice(records(invoice={"advances": advances, "total_advance": 0.0})).totals
    assert totals is not None
    assert str(totals.prepaid_amount) == "100.00"  # BT-113
    assert str(totals.amount_due) == "161.80"  # BT-115


# REQ-002-D074
def test_a_pos_payment_less_its_change_is_paid_already() -> None:
    totals = to_invoice(
        records(invoice={"is_pos": 1, "paid_amount": 300.0, "change_amount": 38.2})
    ).totals
    assert totals is not None
    assert str(totals.prepaid_amount) == "261.80"  # BT-113
    assert totals.amount_due is not None
    assert totals.amount_due.is_zero()  # BT-115


# REQ-002-D074
# REQ-002-D046: BT-5, BT-6, BT-111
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


# REQ-002-D046: BT-6, BT-111
def test_an_invoice_in_the_companys_currency_states_no_tax_currency() -> None:
    invoice = to_invoice(records())
    assert invoice.tax_currency_code is None  # BT-6
    assert invoice.totals is not None
    assert invoice.totals.vat_total_in_tax_currency is None  # BT-111


# Amounts of three places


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


# REQ-002-D049
def test_amounts_of_three_places_are_stated_with_two() -> None:
    invoice = to_invoice(records(precisions=three_places()))
    assert invoice.totals is not None
    assert str(invoice.totals.total_with_vat) == "261.80"  # BT-112
    assert str(invoice.lines[0].net_amount) == "100.00"  # BT-131
    # A price keeps its field's places.
    assert str(invoice.lines[0].net_price) == "50.000"  # BT-146


# REQ-002-D049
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


# REQ-002-D103
def test_a_grand_total_with_a_third_place_is_refused_naming_it() -> None:
    with pytest.raises(MappingError) as refused:
        to_invoice(records(precisions=three_places(), invoice={"grand_total": 261.805}))
    assert (refused.value.term, refused.value.field) == ("BT-115", "Grand Total")


# REQ-002-D050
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


# REQ-001-D078
def test_an_allocated_amount_erpnext_left_unrounded_is_taken_as_it_keeps_it() -> None:
    advances = [{"allocated_amount": 190.19999999999993}]
    totals = to_invoice(records(invoice={"advances": advances})).totals
    assert totals is not None
    assert str(totals.prepaid_amount) == "190.20"  # BT-113
