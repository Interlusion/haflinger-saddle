"""An incoming e-invoice mapped to the values of its purchase invoice draft (REQ-003-PRS-F015).

Codes, items, accounts and tax templates are looked up by the Frappe layer; the mapping gives
each line's unit code and leaves a charge's unit to it.
"""

import dataclasses
from datetime import date
from decimal import Decimal

import pytest
from haflinger import (
    AllowanceCharge,
    CreditTransfer,
    DeliveryNote,
    Identifier,
    Invoice,
    InvoiceLine,
    LogisticsCharge,
    Party,
    Payee,
    PaymentDiscount,
    PaymentInstructions,
    PaymentTerm,
    PrecedingInvoice,
    Totals,
    VatBreakdown,
)

from haflinger_saddle.mapping.errors import MappingError
from haflinger_saddle.mapping.purchase_invoice import (
    TYPE_CODE_REFUSALS,
    DatedSkonto,
    Draft,
    Precisions,
    ScheduleRow,
    checked_totals,
    paid_already,
    skonto_for_schedule,
    skontos,
    term_labels,
    to_draft,
    unknown_accounts,
)

PRECISIONS = Precisions(
    rate=2, quantity=3, amount=2, line_amount=2, rounding="Banker's Rounding (legacy)"
)


def remarks(draft: Draft) -> str:
    """The draft's remarks, as said in English."""
    return "\n".join(str(remark) for remark in draft.remarks)


def line(**changes: object) -> InvoiceLine:
    values: dict[str, object] = {
        "id": "1",
        "quantity": Decimal("3"),
        "unit_code": "H87",
        "net_amount": Decimal("300.00"),
        "net_price": Decimal("100.00"),
        "item_name": "Sattelpflege",
        "seller_item_id": "SP-1",
    }
    return InvoiceLine(**{**values, **changes})  # pyright: ignore[reportArgumentType]


def invoice(**changes: object) -> Invoice:
    values: dict[str, object] = {
        "number": "R-1",
        "issue_date": date(2026, 11, 2),
        "due_date": date(2026, 12, 2),
        "type_code": "380",
        "currency_code": "EUR",
        "lines": (line(),),
        "totals": Totals(total_without_vat=Decimal("300.00")),
    }
    return Invoice(**{**values, **changes})  # pyright: ignore[reportArgumentType]


# REQ-001-D001
# REQ-003-D121: BT-1, BT-2, BT-3, BT-5, BT-9
def test_the_draft_has_the_invoices_number_dates_and_currency() -> None:
    draft = to_draft(invoice(), PRECISIONS)
    assert (draft.bill_no, draft.bill_date, draft.due_date, draft.currency) == (
        "R-1",
        date(2026, 11, 2),
        date(2026, 12, 2),
        "EUR",
    )
    assert (draft.is_return, draft.remarks, draft.discount_amount, draft.reports) == (
        False,
        (),
        None,
        (),
    )


# REQ-001-D001
# REQ-003-D121: BT-1, BT-2, BT-5, BT-9
def test_absent_terms_give_what_the_spec_says() -> None:
    draft = to_draft(invoice(number=None, issue_date=None, due_date=None), PRECISIONS)
    assert (draft.bill_no, draft.bill_date, draft.due_date) == (None, None, None)
    with pytest.raises(MappingError) as refused:
        to_draft(invoice(currency_code=None), PRECISIONS)
    assert refused.value.term == "BT-5"


# REQ-003-D121: BT-129, BT-130, BT-153, BT-154, BT-155
def test_a_line_gives_its_name_description_part_number_quantity_unit_and_rate() -> None:
    (row,) = to_draft(invoice(), PRECISIONS).lines
    assert (row.item_name, row.description, row.supplier_part_no) == (
        "Sattelpflege",
        "Sattelpflege",
        "SP-1",
    )
    assert (str(row.qty), row.unit_code, str(row.rate)) == ("3.000", "H87", "100.00")
    described = to_draft(invoice(lines=(line(item_description="Für Leder"),)), PRECISIONS)
    assert described.lines[0].description == "Für Leder"
    assert (
        to_draft(invoice(lines=(line(seller_item_id=None),)), PRECISIONS).lines[0].supplier_part_no
        is None
    )


# REQ-003-D121: BT-129, BT-130, BT-153
@pytest.mark.parametrize(
    ("changes", "term"),
    [
        ({"item_name": None}, "BT-153"),
        ({"quantity": None}, "BT-129"),
        ({"unit_code": None}, "BT-130"),
    ],
)
def test_a_line_without_a_required_term_waits(changes: dict[str, object], term: str) -> None:
    with pytest.raises(MappingError) as refused:
        to_draft(invoice(lines=(line(**changes),)), PRECISIONS)
    assert (refused.value.term, refused.value.row) == (term, 1)


# REQ-003-D139
def test_the_rate_is_the_net_price_per_its_base_quantity() -> None:
    priced = line(
        quantity=Decimal("3"),
        net_price=Decimal("250.00"),
        base_quantity=Decimal("100"),
        net_amount=Decimal("7.50"),
    )
    draft = to_draft(invoice(lines=(priced,)), PRECISIONS)
    assert (str(draft.lines[0].rate), draft.reports) == ("2.50", ())


# REQ-003-D140
def test_a_rate_that_had_to_be_rounded_is_reported() -> None:
    rounded = line(quantity=Decimal("3"), net_price=Decimal("3.33"), net_amount=Decimal("10.00"))
    draft = to_draft(invoice(lines=(rounded,)), PRECISIONS)
    assert str(draft.lines[0].rate) == "3.33"
    (report,) = draft.reports
    assert (report.term, report.field, report.row) == ("BT-131", "Rate", 1)


# REQ-003-D143, REQ-003-D144, REQ-003-D145, REQ-003-D146, REQ-003-D147
def test_the_sites_rounding_decides_the_rate() -> None:
    # Banker's Rounding, as Frappe's setup wizard sets it, rounds a half cent to the even cent,
    # as ERPNext then computes the line's amount: 42.625 gives 42.62, 149.625 gives 149.62.
    bankers = PRECISIONS._replace(rounding="Banker's Rounding")
    half = line(quantity=Decimal("0.5"), net_price=Decimal("85.25"), net_amount=Decimal("42.63"))
    draft = to_draft(invoice(lines=(half,)), bankers)
    assert (str(draft.lines[0].rate), draft.reports) == ("85.26", ())
    odd = line(quantity=Decimal("1.75"), net_price=Decimal("85.50"), net_amount=Decimal("149.63"))
    (report,) = to_draft(invoice(lines=(odd,)), bankers).reports
    assert (report.term, report.row) == ("BT-131", 1)
    # A credit note's negative half cent to the even cent too: -21.375 gives -21.38.
    priced = line(quantity=Decimal("0.25"), net_price=Decimal("85.50"), net_amount=Decimal("21.38"))
    for returned in (
        invoice(type_code="381", lines=(priced,)),
        invoice(
            lines=(
                line(
                    quantity=Decimal("-0.25"),
                    net_price=Decimal("85.50"),
                    net_amount=Decimal("-21.38"),
                ),
            ),
            totals=Totals(total_without_vat=Decimal("-21.38")),
        ),
    ):
        draft = to_draft(returned, bankers)
        assert (str(draft.lines[0].rate), draft.reports) == ("85.50", ())
        assert draft.lines[0].net_amount == Decimal("-21.38")
    # Commercial Rounding rounds it away from 0, as the supplier: -21.38.
    commercial = PRECISIONS._replace(rounding="Commercial Rounding")
    draft = to_draft(invoice(type_code="381", lines=(priced,)), commercial)
    assert (str(draft.lines[0].rate), draft.reports) == ("85.50", ())


def test_a_lines_net_amount_is_kept_to_check_erpnexts_amount_where_no_rate_is_reported() -> None:
    priced = line(quantity=Decimal("0.25"), net_price=Decimal("85.50"), net_amount=Decimal("21.38"))
    off = line(quantity=Decimal("3"), net_price=Decimal("3.33"), net_amount=Decimal("10.00"))
    draft = to_draft(invoice(lines=(priced, off)), PRECISIONS)
    assert [drafted.net_amount for drafted in draft.lines] == [Decimal("21.38"), None]
    # Rounded at the line amounts' precision, not the document's: 2.6125 to 2.613.
    fine = PRECISIONS._replace(line_amount=3)
    precise = line(
        quantity=Decimal("0.25"), net_price=Decimal("10.45"), net_amount=Decimal("2.613")
    )
    draft = to_draft(invoice(lines=(precise,)), fine)
    assert (str(draft.lines[0].rate), draft.reports) == ("10.45", ())


# REQ-003-D141, REQ-003-D142
def test_a_price_times_a_fraction_keeps_the_price() -> None:
    # The supplier rounds each line's net amount half up: 21.375 and 149.625.
    for quantity, amount in (("0.25", "21.38"), ("1.75", "149.63")):
        priced = line(
            quantity=Decimal(quantity), net_price=Decimal("85.50"), net_amount=Decimal(amount)
        )
        draft = to_draft(invoice(lines=(priced,)), PRECISIONS)
        assert (str(draft.lines[0].rate), draft.reports) == ("85.50", ())
    # ERPNext rounds a return's negative half cent toward 0: only an exact price is taken.
    priced = line(quantity=Decimal("0.25"), net_price=Decimal("85.50"), net_amount=Decimal("21.38"))
    negative = line(
        quantity=Decimal("-0.25"), net_price=Decimal("85.50"), net_amount=Decimal("-21.38")
    )
    for returned in (
        invoice(type_code="381", lines=(priced,)),
        invoice(lines=(negative,), totals=Totals(total_without_vat=Decimal("-21.38"))),
    ):
        draft = to_draft(returned, PRECISIONS)
        assert (str(draft.lines[0].rate), draft.reports) == ("85.52", ())
    exact = line(quantity=Decimal("0.5"), net_price=Decimal("85.50"), net_amount=Decimal("42.75"))
    credit_note = to_draft(invoice(type_code="381", lines=(exact,)), PRECISIONS)
    assert (str(credit_note.lines[0].rate), credit_note.reports) == ("85.50", ())
    # A price that doesn't give the net amount, rounded, isn't taken.
    off = line(quantity=Decimal("0.25"), net_price=Decimal("85.50"), net_amount=Decimal("21.39"))
    assert str(to_draft(invoice(lines=(off,)), PRECISIONS).lines[0].rate) == "85.56"


def test_a_quantity_with_more_places_than_its_field_waits() -> None:
    with pytest.raises(MappingError) as refused:
        to_draft(invoice(lines=(line(quantity=Decimal("1.2345")),)), PRECISIONS)
    assert refused.value.term == "BT-129"


# REQ-003-D159
def test_a_credit_note_gives_a_return_with_negative_quantities_naming_what_it_corrects() -> None:
    credit_note = invoice(
        type_code="381",
        preceding_invoices=(PrecedingInvoice(number="RE-1001"),),
        totals=Totals(total_without_vat=Decimal("280.00"), allowance_total=Decimal("20.00")),
        allowances=(AllowanceCharge(amount=Decimal("20.00"), reason="Rabatt"),),
    )
    draft = to_draft(credit_note, PRECISIONS)
    assert draft.is_return
    assert str(draft.lines[0].qty) == "-3.000"
    assert str(draft.lines[0].rate) == "100.00"
    assert "Corrects RE-1001" in remarks(draft)
    assert str(draft.discount_amount) == "-20.00"


# REQ-003-D161
# REQ-003-D121: BT-3, BT-109
def test_an_invoice_with_a_negative_net_total_gives_a_return_as_stated() -> None:
    negative = invoice(
        type_code="384",
        lines=(line(quantity=Decimal("-3"), net_amount=Decimal("-300.00")),),
        totals=Totals(total_without_vat=Decimal("-300.00")),
    )
    draft = to_draft(negative, PRECISIONS)
    assert draft.is_return
    assert (str(draft.lines[0].qty), str(draft.lines[0].rate)) == ("-3.000", "100.00")


# REQ-003-D158, REQ-003-D162
@pytest.mark.parametrize("code", ["384", "389"])
def test_another_type_code_waits_naming_it_unless_the_operator_makes_the_draft(code: str) -> None:
    other = invoice(type_code=code)
    with pytest.raises(MappingError) as refused:
        to_draft(other, PRECISIONS)
    assert refused.value.term == "BT-3"
    assert code in refused.value.reason
    assert not to_draft(other, PRECISIONS, any_type=True).is_return


def test_the_type_code_refusals_are_those_the_frappe_layer_tells_apart() -> None:
    corrected = invoice(type_code="384", preceding_invoices=(PrecedingInvoice(number="R-1"),))
    for refused in (invoice(type_code="389"), corrected):
        with pytest.raises(MappingError) as error:
            to_draft(refused, PRECISIONS)
        assert error.value.message.text in TYPE_CODE_REFUSALS


# REQ-003-D121: BG-21, BT-99, BT-104, BT-105
def test_a_charge_gives_a_line_named_after_its_reason() -> None:
    charged = invoice(
        charges=(
            AllowanceCharge(amount=Decimal("12.50"), reason="Fracht", reason_code="FC"),
            AllowanceCharge(amount=Decimal("2.00"), reason_code="ABL"),
        )
    )
    _, freight, other = to_draft(charged, PRECISIONS).lines
    assert (freight.item_name, str(freight.qty), str(freight.rate), freight.unit_code) == (
        "Fracht",
        "1.000",
        "12.50",
        None,
    )
    assert other.item_name == "ABL"


# REQ-003-D121: BT-107
def test_the_document_allowances_give_the_additional_discount() -> None:
    discounted = invoice(
        allowances=(
            AllowanceCharge(amount=Decimal("15.00"), reason="Rabatt"),
            AllowanceCharge(amount=Decimal("5.00"), reason="Treue"),
        ),
        totals=Totals(total_without_vat=Decimal("280.00"), allowance_total=Decimal("20.00")),
    )
    assert str(to_draft(discounted, PRECISIONS).discount_amount) == "20.00"


# REQ-003-D155
def test_a_credit_note_with_a_negative_net_total_waits() -> None:
    negative = invoice(
        type_code="381",
        lines=(line(quantity=Decimal("-3"), net_amount=Decimal("-300.00")),),
        totals=Totals(total_without_vat=Decimal("-300.00")),
    )
    with pytest.raises(MappingError) as refused:
        to_draft(negative, PRECISIONS)
    assert refused.value.term == "BT-109"
    # Naming its type code and net total.
    assert "381" in str(refused.value)
    assert "-300.00" in str(refused.value)


def test_an_e_invoice_without_a_type_code_gives_an_invoice() -> None:
    assert not to_draft(invoice(type_code=None), PRECISIONS).is_return


def test_a_number_beyond_erpnexts_columns_waits_naming_it() -> None:
    huge = line(net_price=Decimal("1" * 27), net_amount=None)
    with pytest.raises(MappingError) as refused:
        to_draft(invoice(lines=(huge,)), PRECISIONS)
    assert (refused.value.field, refused.value.row) == ("Rate", 1)
    large = line(quantity=Decimal("0.001"), net_price=None, net_amount=Decimal("11111111111"))
    with pytest.raises(MappingError):
        to_draft(invoice(lines=(large,)), PRECISIONS)


def test_an_allowance_without_an_amount_waits() -> None:
    unpriced = invoice(allowances=(AllowanceCharge(reason="Rabatt", percentage=Decimal(5)),))
    with pytest.raises(MappingError) as refused:
        to_draft(unpriced, PRECISIONS)
    assert refused.value.term == "BT-92"


def test_a_line_of_quantity_zero_waits_naming_it() -> None:
    for zero in (line(quantity=Decimal(0), net_price=None), line(quantity=Decimal(0))):
        with pytest.raises(MappingError) as refused:
            to_draft(invoice(lines=(zero,)), PRECISIONS)
        assert (refused.value.term, refused.value.row) == ("BT-129", 1)


def test_a_refusal_names_the_draft_field_its_findings_name() -> None:
    # The field a refusal names is the one a finding on its term names (REQ-001-PRS-F004), as
    # the Purchase Invoice's form labels it, without its table.
    credit_note = invoice(type_code="381", totals=Totals(total_without_vat=Decimal("-300.00")))
    for refused_invoice in (
        invoice(lines=(line(quantity=Decimal(0)),)),
        invoice(type_code="389"),
        credit_note,
    ):
        with pytest.raises(MappingError) as refused:
            to_draft(refused_invoice, PRECISIONS)
        term = "BT-3" if refused.value.term == "BT-109" else refused.value.term
        assert term is not None
        (label,) = term_labels([term])
        assert refused.value.field == label.removesuffix(" (Purchase Invoice Item)")


# REQ-003-D122, REQ-003-D123, REQ-003-D150
# REQ-003-D121: BT-129, BT-131
def test_a_line_of_text_is_left_out() -> None:
    text = line(
        id="2",
        quantity=Decimal(0),
        net_amount=Decimal("0.00"),
        net_price=None,
        unit_code=None,
        item_name="Lieferung frei Haus",
    )
    unpriced = dataclasses.replace(text, id="3", net_amount=None, item_name="Hinweis")
    draft = to_draft(invoice(lines=(line(), text, unpriced)), PRECISIONS)
    assert [row.item_name for row in draft.lines] == ["Sattelpflege"]
    assert draft.left_out == ("Lieferung frei Haus", "Hinweis")
    # The rows after it are the draft's.
    charged = invoice(lines=(text, line()), charges=(AllowanceCharge(amount=Decimal(1)),))
    with pytest.raises(MappingError) as refused:
        to_draft(charged, PRECISIONS)
    assert refused.value.row == 2
    with pytest.raises(MappingError) as refused:
        to_draft(invoice(lines=(text,)), PRECISIONS)
    assert refused.value.term == "BG-25"
    # While the intake waits, a line is named by its place in the e-invoice.
    with pytest.raises(MappingError) as refused:
        to_draft(invoice(lines=(text, line(unit_code=None))), PRECISIONS)
    assert (refused.value.term, refused.value.row) == ("BT-130", 2)


# REQ-003-D275
def test_a_long_item_name_is_cut_and_kept_whole_in_the_description() -> None:
    name = " ".join(["Schraube"] * 20)
    (row,) = to_draft(invoice(lines=(line(item_name=name),)), PRECISIONS).lines
    assert len(row.item_name) == 140
    assert row.item_name.endswith("…")
    assert row.description == name
    with pytest.raises(MappingError) as refused:
        to_draft(invoice(number="R" * 141), PRECISIONS)
    assert refused.value.term == "BT-1"


def test_a_description_is_html_with_its_text_and_line_breaks() -> None:
    text = "Kabel <3m> & schwarz\nRolle à 50 m"
    (row,) = to_draft(invoice(lines=(line(item_description=text),)), PRECISIONS).lines
    assert row.description == "Kabel &lt;3m&gt; &amp; schwarz<br>Rolle à 50 m"


def test_a_zero_on_a_credit_note_has_no_sign() -> None:
    credit_note = invoice(
        type_code="381",
        totals=Totals(total_without_vat=Decimal("300.00"), allowance_total=Decimal(0)),
    )
    assert str(to_draft(credit_note, PRECISIONS).discount_amount) == "0.00"


def test_a_base_quantity_of_zero_waits() -> None:
    with pytest.raises(MappingError) as refused:
        to_draft(invoice(lines=(line(base_quantity=Decimal(0)),)), PRECISIONS)
    assert (refused.value.term, refused.value.row) == ("BT-149", 1)


def test_a_long_supplier_part_number_is_cut() -> None:
    (row,) = to_draft(invoice(lines=(line(seller_item_id="P" * 150),)), PRECISIONS).lines
    assert row.supplier_part_no is not None
    assert len(row.supplier_part_no) == 140


# REQ-003-D210
def test_the_main_vat_group_has_the_largest_taxable_amount() -> None:
    groups = (
        VatBreakdown(category_code="S", rate=Decimal(7), taxable_amount=Decimal("100.00")),
        VatBreakdown(category_code="S", rate=Decimal(19), taxable_amount=Decimal("300.00")),
    )
    draft = to_draft(invoice(vat_breakdown=groups), PRECISIONS)
    assert (draft.vat_category, draft.vat_rate) == ("S", Decimal(19))
    equal = (
        VatBreakdown(category_code="S", rate=Decimal(7), taxable_amount=Decimal("300.00")),
        VatBreakdown(category_code="AE", rate=Decimal(0), taxable_amount=Decimal("300.00")),
    )
    assert to_draft(invoice(vat_breakdown=equal), PRECISIONS).vat_category == "S"
    assert to_draft(invoice(), PRECISIONS).vat_category is None


def test_a_line_and_a_charge_carry_their_vat_and_identifiers() -> None:
    gtin = Identifier(value="2001234567893", scheme="0160")
    taxed = line(
        vat_category_code="S", vat_rate=Decimal(7), buyer_item_id="B-1", standard_item_id=gtin
    )
    charge = AllowanceCharge(
        amount=Decimal("10.00"), reason="Fracht", vat_category_code="S", vat_rate=Decimal(7)
    )
    row, freight = to_draft(invoice(lines=(taxed,), charges=(charge,)), PRECISIONS).lines
    assert (row.buyer_item_id, row.gtin, row.vat_category, row.vat_rate) == (
        "B-1",
        "2001234567893",
        "S",
        Decimal(7),
    )
    assert (freight.vat_category, freight.vat_rate, freight.gtin) == ("S", Decimal(7), None)


def test_a_negative_invoices_main_vat_group_is_its_largest() -> None:
    groups = (
        VatBreakdown(category_code="S", rate=Decimal(7), taxable_amount=Decimal("-100.00")),
        VatBreakdown(category_code="S", rate=Decimal(19), taxable_amount=Decimal("-300.00")),
    )
    assert to_draft(invoice(vat_breakdown=groups), PRECISIONS).vat_rate == Decimal(19)


def test_the_totals_to_check_are_in_erpnexts_signs() -> None:
    totals = Totals(
        total_without_vat=Decimal("300.00"),
        vat_total=Decimal("57.00"),
        total_with_vat=Decimal("357.00"),
        vat_total_in_tax_currency=Decimal("50.00"),
    )
    checked = checked_totals(invoice(type_code="381", totals=totals), "EUR")
    assert [(total.term, str(total.stated)) for total in checked] == [
        ("BT-109", "-300.00"),
        ("BT-110", "-57.00"),
        ("BT-112", "-357.00"),
    ]


def test_bt_111_is_checked_only_in_the_companys_currency() -> None:
    totals = Totals(vat_total=Decimal("57.00"), vat_total_in_tax_currency=Decimal("50.00"))
    usd = invoice(currency_code="USD", tax_currency_code="EUR", totals=totals)
    assert [total.term for total in checked_totals(usd, "EUR")] == ["BT-110", "BT-111"]
    assert [total.term for total in checked_totals(usd, "CHF")] == ["BT-110"]


# REQ-003-D221
def test_the_rounding_is_checked_where_the_amount_due_is_stated() -> None:
    rounded = Totals(
        total_with_vat=Decimal("357.00"),
        rounding_amount=Decimal("0.40"),
        amount_due=Decimal("357.40"),
    )
    checked = checked_totals(invoice(totals=rounded), "EUR")
    assert [(total.term, total.field, str(total.stated)) for total in checked][-1] == (
        "BT-114",
        "rounding_adjustment",
        "0.40",
    )
    credit_note = checked_totals(invoice(type_code="381", totals=rounded), "EUR")
    assert (credit_note[-1].term, str(credit_note[-1].stated)) == ("BT-114", "-0.40")
    # None stated is none made.
    unrounded = Totals(total_with_vat=Decimal("357.00"), amount_due=Decimal("357.00"))
    last = checked_totals(invoice(totals=unrounded), "EUR")[-1]
    assert (last.term, last.stated) == ("BT-114", Decimal(0))
    without = Totals(total_with_vat=Decimal("357.00"))
    assert [total.term for total in checked_totals(invoice(totals=without), "EUR")] == ["BT-112"]


# REQ-003-D190
def test_accounts_the_supplier_doesnt_hold_are_named_with_another_payee() -> None:
    transfers = (
        CreditTransfer(account_id="DE79 0000 0000 1234 5678 90"),
        CreditTransfer(account_id="DE16000000002345678901"),
    )
    paid_to = invoice(payment_instructions=PaymentInstructions(credit_transfers=transfers))
    assert unknown_accounts(paid_to, {"DE79000000001234567890"}) == [
        ("DE16000000002345678901", None)
    ]
    factored = dataclasses.replace(
        paid_to, seller=Party(name="Example Lieferant GmbH"), payee=Payee(name="Example Factor AG")
    )
    assert unknown_accounts(factored, set())[0] == ("DE79000000001234567890", "Example Factor AG")


# REQ-003-D233
def test_what_was_paid_or_is_collected_already() -> None:
    prepaid = Totals(
        total_with_vat=Decimal("357.00"),
        prepaid_amount=Decimal("100.00"),
        amount_due=Decimal("257.00"),
    )
    assert paid_already(invoice(totals=prepaid)) == (Decimal("100.00"), None)
    debited = invoice(payment_instructions=PaymentInstructions(means_code="59"))
    assert paid_already(debited) == (None, "59")
    assert paid_already(invoice(payment_instructions=PaymentInstructions(means_code="58"))) == (
        None,
        None,
    )


# REQ-003-D235
def test_a_card_payment_is_collected_already() -> None:
    # As by direct debit: the supplier collects it, and no account is there to pay to.
    for code in ("48", "54", "55"):
        card = PaymentInstructions(
            means_code=code,
            credit_transfers=(CreditTransfer(account_id="DE16000000002345678901"),),
        )
        stated = invoice(payment_instructions=card)
        assert paid_already(stated) == (None, code)
        assert unknown_accounts(stated, set()) == []


def test_a_rounding_amount_or_nothing_prepaid_is_not_paid_already() -> None:
    rounded = Totals(
        total_with_vat=Decimal("100.04"),
        rounding_amount=Decimal("-0.04"),
        amount_due=Decimal("100.00"),
    )
    assert paid_already(invoice(totals=rounded)) == (None, None)
    nothing = Totals(prepaid_amount=Decimal("0.00"), total_with_vat=Decimal("357.00"))
    assert paid_already(invoice(totals=nothing)) == (None, None)


def test_an_invoice_collected_names_no_account_to_pay_to() -> None:
    collected = PaymentInstructions(
        means_code="59", credit_transfers=(CreditTransfer(account_id="DE16000000002345678901"),)
    )
    assert unknown_accounts(invoice(payment_instructions=collected), set()) == []


# REQ-003-D191
def test_a_credit_note_asks_for_no_payment() -> None:
    debited = PaymentInstructions(
        means_code="59", credit_transfers=(CreditTransfer(account_id="DE16000000002345678901"),)
    )
    transfer = PaymentInstructions(
        means_code="58", credit_transfers=(CreditTransfer(account_id="DE16000000002345678901"),)
    )
    nothing_due = Totals(total_with_vat=Decimal("357.00"), amount_due=Decimal("0.00"))
    for asks_nothing in (
        invoice(type_code="381"),
        invoice(totals=nothing_due),
    ):
        for instructions in (debited, transfer):
            stated = dataclasses.replace(asks_nothing, payment_instructions=instructions)
            assert unknown_accounts(stated, set()) == []
            assert paid_already(stated) == (None, None)


def test_cash_is_to_be_checked_and_paid_by_no_transfer() -> None:
    cash = PaymentInstructions(
        means_code="10", credit_transfers=(CreditTransfer(account_id="DE16000000002345678901"),)
    )
    assert paid_already(invoice(payment_instructions=cash)) == (None, "10")
    assert unknown_accounts(invoice(payment_instructions=cash), set()) == []


def skonto_invoice(terms: str, **totals: str) -> Invoice:
    """An invoice dated 2026-11-02 with the payment terms `terms`, its total with VAT and its
    amount due 357.00 unless `totals` gives them."""
    amounts = {"total_with_vat": "357.00", "amount_due": "357.00", **totals}
    stated = Totals(**{key: Decimal(value) for key, value in amounts.items()})  # pyright: ignore[reportArgumentType]
    return invoice(payment_terms=terms, totals=stated)


def test_each_skonto_with_its_last_day() -> None:
    terms = "#SKONTO#TAGE=14#PROZENT=2.00#\n#SKONTO#TAGE=8#PROZENT=3.00#BASISBETRAG=357.00#"
    assert skontos(skonto_invoice(terms)) == [
        DatedSkonto(Decimal("2.00"), None, 14, date(2026, 11, 16)),
        DatedSkonto(Decimal("3.00"), Decimal("357.00"), 8, date(2026, 11, 10)),
    ]
    # The one ending first, which a row of the payment schedule can hold (REQ-003-PRS-F025).
    assert skonto_for_schedule(skonto_invoice(terms)) == skontos(skonto_invoice(terms))[1]
    assert skontos(invoice(payment_terms="Zahlbar innerhalb von 30 Tagen")) == []


def test_a_skonto_without_a_last_day_is_shown_without_one() -> None:
    endless = skonto_invoice("#SKONTO#TAGE=999999999#PROZENT=2.00#")
    assert skontos(endless) == [DatedSkonto(Decimal("2.00"), None, 999999999, None)]
    assert skonto_for_schedule(endless) is None
    undated = dataclasses.replace(skonto_invoice("#SKONTO#TAGE=10#PROZENT=2.00#"), issue_date=None)
    assert skontos(undated)[0].last_day is None


@pytest.mark.parametrize(
    ("terms", "totals"),
    [
        ("#SKONTO#TAGE=10#PROZENT=2.00#BASISBETRAG=300.00#", {}),
        ("#SKONTO#TAGE=10#PROZENT=2.00#", {"prepaid_amount": "100.00", "amount_due": "257.00"}),
        ("#SKONTO#TAGE=10#PROZENT=2.00#", {"rounding_amount": "0.40", "amount_due": "357.40"}),
        ("#SKONTO#TAGE=10#PROZENT=2.00#\n#SKONTO#TAGE=999999999#PROZENT=1.00#", {}),
    ],
)
def test_a_skonto_on_less_than_the_grand_total_is_for_the_reviewer(
    terms: str, totals: dict[str, str]
) -> None:
    assert skontos(skonto_invoice(terms, **totals))
    assert skonto_for_schedule(skonto_invoice(terms, **totals)) is None


def test_a_skonto_of_nothing_is_for_no_row() -> None:
    # ERPNext keeps no discount date on a row without a discount (REQ-003-PRS-F025).
    assert skonto_for_schedule(skonto_invoice("#SKONTO#TAGE=10#PROZENT=0.00#")) is None


# REQ-003-D240
def test_a_past_skonto_gives_no_warning() -> None:
    terms = "#SKONTO#TAGE=8#PROZENT=3.00#\n#SKONTO#TAGE=14#PROZENT=2.00#"
    on = {
        date(2026, 11, 10): Decimal("3.00"),
        date(2026, 11, 11): Decimal("2.00"),
        date(2026, 11, 16): Decimal("2.00"),
        date(2026, 11, 17): None,
    }
    for today, percent in on.items():
        found = skonto_for_schedule(skonto_invoice(terms), today=today)
        assert (found.percent if found else None) == percent, today


def term(
    description: str | None,
    due_date: date | None,
    amount: Decimal | None,
    discount: PaymentDiscount | None = None,
) -> PaymentTerm:
    """A payment term: its terms (BT-20), due date (BT-9), partial amount (BT-X-275) and
    discount (BG-X-44)."""
    return PaymentTerm(
        description=description, due_date=due_date, partial_amount=amount, discount=discount
    )


def scheduled(
    *terms: PaymentTerm, grand_total: str = "357.00", due: str | None = "357.00"
) -> Invoice:
    """An invoice of 357.00 with its VAT, payable by the terms."""
    totals = Totals(
        total_without_vat=Decimal("300.00"),
        total_with_vat=Decimal(grand_total),
        amount_due=None if due is None else Decimal(due),
    )
    return invoice(payment_schedule=terms, totals=totals)


HALF = Decimal("178.50")


# REQ-003-D127
# REQ-003-D121: BT-9, BT-20, BT-X-275
def test_payment_terms_give_the_schedule_rows() -> None:
    draft = to_draft(
        scheduled(
            term("Erste Hälfte", date(2026, 11, 16), HALF),
            term("Zweite Hälfte", date(2026, 12, 16), HALF),
        ),
        PRECISIONS,
    )
    assert draft.schedule == (
        ScheduleRow(date(2026, 11, 16), HALF, "Erste Hälfte"),
        ScheduleRow(date(2026, 12, 16), HALF, "Zweite Hälfte"),
    )
    assert draft.schedule_warning is None


def test_a_terms_discount_is_left_to_the_reviewer() -> None:
    discount = PaymentDiscount(
        basis_period=Decimal("10"), basis_period_unit="DAY", percent=Decimal("2")
    )
    draft = to_draft(
        scheduled(
            term("Mit Skonto", date(2026, 11, 16), HALF, discount),
            term(None, date(2026, 12, 16), HALF),
        ),
        PRECISIONS,
    )
    assert [row.amount for row in draft.schedule] == [HALF, HALF]


# REQ-003-D128
# REQ-003-D121: BT-9, BT-112, BT-115, BT-X-275
@pytest.mark.parametrize(
    ("terms", "due", "reason"),
    [
        (
            (
                term(None, date(2026, 11, 16), HALF),
                term(None, date(2026, 12, 16), Decimal("100.00")),
            ),
            "357.00",
            "add up to 278.50",
        ),
        (
            (term(None, date(2026, 11, 16), HALF), term(None, date(2026, 12, 16), None)),
            "357.00",
            "no due date or no partial amount",
        ),
        (
            (term(None, None, HALF), term(None, date(2026, 12, 16), HALF)),
            "357.00",
            "no due date or no partial amount",
        ),
        (
            (term(None, date(2026, 12, 16), HALF), term(None, date(2026, 12, 16), HALF)),
            "357.00",
            "due on one day",
        ),
        # Something paid already: the terms add up to the grand total, the amount due is less.
        (
            (term(None, date(2026, 11, 16), HALF), term(None, date(2026, 12, 16), HALF)),
            "307.00",
            "the amount due (BT-115) 307.00",
        ),
        (
            (term(None, date(2026, 11, 16), HALF), term(None, date(2026, 12, 16), HALF)),
            None,
            "the amount due (BT-115) -",
        ),
    ],
)
def test_payment_terms_that_dont_fit_give_no_rows_and_a_warning(
    terms: tuple[PaymentTerm, ...], due: str | None, reason: str
) -> None:
    draft = to_draft(scheduled(*terms, due=due), PRECISIONS)
    assert draft.schedule == ()
    assert draft.schedule_warning is not None
    assert reason in str(draft.schedule_warning)
    assert "None" not in str(draft.schedule_warning)


# REQ-003-D129
def test_a_single_term_without_a_partial_amount_is_no_schedule() -> None:
    # As Haflinger gives it for one term with discount terms: BT-9 and BT-20 say it.
    discount = PaymentDiscount(
        basis_period=Decimal("10"), basis_period_unit="DAY", percent=Decimal("2")
    )
    draft = to_draft(scheduled(term(None, date(2026, 12, 16), None, discount)), PRECISIONS)
    assert (draft.schedule, draft.schedule_warning) == ((), None)


def test_a_skonto_in_a_later_payment_term_is_shown() -> None:
    terms = (
        term("Zahlbar bis 30.12.", date(2026, 12, 30), None),
        term("#SKONTO#TAGE=10#PROZENT=2.00#", None, None),
    )
    stated = dataclasses.replace(skonto_invoice("Zahlbar bis 30.12."), payment_schedule=terms)
    assert skontos(stated) == [DatedSkonto(Decimal("2.00"), None, 10, date(2026, 11, 12))]


# REQ-003-D121: BT-20, BT-X-275
def test_without_payment_terms_there_is_no_schedule() -> None:
    draft = to_draft(invoice(), PRECISIONS)
    assert (draft.schedule, draft.schedule_warning) == ((), None)


def test_a_return_gets_no_schedule() -> None:
    terms = (
        term(None, date(2026, 11, 16), HALF),
        term(None, date(2026, 12, 16), HALF),
    )
    draft = to_draft(dataclasses.replace(scheduled(*terms), type_code="381"), PRECISIONS)
    assert (draft.is_return, draft.schedule, draft.schedule_warning) == (True, (), None)


# REQ-003-D160
# REQ-003-D121: BT-25
def test_an_invoice_naming_an_earlier_one_refers_to_it_in_the_remarks() -> None:
    # As a debit note goes, an invoice for an amount added to an earlier one.
    draft = to_draft(invoice(preceding_invoices=(PrecedingInvoice(number="RE-1001"),)), PRECISIONS)
    assert not draft.is_return
    assert remarks(draft) == "Refers to RE-1001"


# REQ-003-D273
# REQ-003-D121: BT-13, BT-14, BT-X-147
def test_the_orders_are_named_in_the_remarks() -> None:
    draft = to_draft(
        invoice(
            purchase_order_reference="PO  4711",
            purchase_order_date=date(2026, 10, 1),
            sales_order_reference="AB-<b>9",
        ),
        PRECISIONS,
    )
    # As stated, its spaces too; each a text of its own, to translate.
    assert (
        remarks(draft) == "Purchase order PO  4711 of 2026-10-01\nSupplier's sales order AB-&lt;b>9"
    )
    assert [remark.text for remark in draft.remarks] == [
        "Purchase order {0} of {1}",
        "Supplier's sales order {0}",
    ]


# REQ-003-D130
# REQ-003-D121: BT-13, BT-14, BT-X-146, BT-X-147
def test_the_orders_dates_are_named_in_the_remarks() -> None:
    dates = {"purchase_order_date": date(2026, 10, 1), "sales_order_date": date(2026, 10, 2)}
    draft = to_draft(
        invoice(purchase_order_reference="PO-4711", sales_order_reference="AB-9", **dates),
        PRECISIONS,
    )
    assert remarks(draft) == (
        "Purchase order PO-4711 of 2026-10-01\nSupplier's sales order AB-9 of 2026-10-02"
    )
    # A date without its order.
    assert remarks(to_draft(invoice(**dates), PRECISIONS)) == (
        "Purchase order of 2026-10-01\nSupplier's sales order of 2026-10-02"
    )


# REQ-003-D131
# REQ-003-D121: BG-X-83
def test_a_lines_delivery_note_reaches_it() -> None:
    noted = line(
        delivery_note=DeliveryNote(reference="LS-<i>17", line_id="3", date=date(2026, 10, 30))
    )
    (drafted,) = to_draft(invoice(lines=(noted,)), PRECISIONS).lines
    assert (drafted.delivery_note, drafted.delivery_note_date) == (
        "LS-&lt;i>17",
        date(2026, 10, 30),
    )


# REQ-003-D121: BG-X-42
def test_a_logistics_charge_gives_a_line() -> None:
    freight = LogisticsCharge(
        description="Fracht", amount=Decimal("10.00"), vat_category_code="S", vat_rate=Decimal("19")
    )
    draft = to_draft(invoice(logistics_charges=(freight,)), PRECISIONS)
    charged = draft.lines[-1]
    assert (charged.item_name, charged.qty, charged.rate, charged.unit_code) == (
        "Fracht",
        Decimal("1"),
        Decimal("10.00"),
        None,
    )
    assert (charged.vat_category, charged.vat_rate) == ("S", Decimal("19"))
    unnamed = LogisticsCharge(
        description=None, amount=Decimal("5.00"), vat_category_code="S", vat_rate=Decimal("19")
    )
    assert to_draft(invoice(logistics_charges=(unnamed,)), PRECISIONS).lines[-1].item_name == (
        "Logistics charge"
    )
    unpriced = LogisticsCharge(
        description="Fracht", amount=None, vat_category_code="S", vat_rate=Decimal("19")
    )
    with pytest.raises(MappingError) as refused:
        to_draft(invoice(logistics_charges=(unpriced,)), PRECISIONS)
    assert refused.value.term == "BT-X-272"


# An e-invoice without lines, as Factur-X MINIMUM and BASIC WL state one: its VAT breakdown, a
# document allowance and charge, which the breakdown's taxable amounts hold.
WITHOUT_LINES: dict[str, object] = {
    "lines": (),
    "vat_breakdown": (
        VatBreakdown(category_code="S", rate=Decimal("19.00"), taxable_amount=Decimal("200.00")),
        VatBreakdown(category_code="S", rate=Decimal("7.00"), taxable_amount=Decimal("100.00")),
    ),
    "allowances": (AllowanceCharge(amount=Decimal("10.00"), reason="Rabatt"),),
    "charges": (AllowanceCharge(amount=Decimal("5.00"), reason="Fracht"),),
}


def summary(draft: Draft) -> list[tuple[str, Decimal, Decimal, str | None, Decimal | None]]:
    return [
        (line.item_name, line.qty, line.rate, line.vat_category, line.vat_rate)
        for line in draft.lines
    ]


# REQ-003-D163
def test_an_e_invoice_without_lines_gives_a_line_per_vat_group() -> None:
    draft = to_draft(invoice(**WITHOUT_LINES), PRECISIONS)
    assert summary(draft) == [
        ("Invoice R-1, VAT S 19 %", Decimal("1.000"), Decimal("200.00"), "S", Decimal("19.00")),
        ("Invoice R-1, VAT S 7 %", Decimal("1.000"), Decimal("100.00"), "S", Decimal("7.00")),
    ]
    # Each a line without an item or a unit code, its name the app's, to translate.
    assert {(line.unit_code, line.supplier_part_no) for line in draft.lines} == {(None, None)}
    assert [line.named and line.named.text for line in draft.lines] == [
        "Invoice {0}, VAT {1} {2} %"
    ] * 2
    # The allowance and the charge are in the groups' taxable amounts already.
    assert draft.discount_amount is None
    assert [str(note) for note in draft.notes] == [
        "The e-invoice states no lines: the draft has a line for each VAT category and rate of "
        "its VAT breakdown; check it against the e-invoice's readable copy, such as the PDF"
    ]


# REQ-003-D164
def test_an_e_invoice_without_lines_or_breakdown_gives_a_line_of_its_net_total() -> None:
    draft = to_draft(invoice(lines=()), PRECISIONS)
    assert summary(draft) == [
        ("Invoice R-1, net total", Decimal("1.000"), Decimal("300.00"), None, None)
    ]
    assert [str(note) for note in draft.notes] == [
        "The e-invoice states no lines: the draft has a line of its net total; check it against "
        "the e-invoice's readable copy, such as the PDF"
    ]


# REQ-003-D165
def test_a_credit_note_without_lines_gives_a_return_of_minus_one() -> None:
    for stated in (
        invoice(type_code="381", lines=()),
        invoice(lines=(), totals=Totals(total_without_vat=Decimal("-300.00"))),
    ):
        draft = to_draft(stated, PRECISIONS)
        assert draft.is_return
        assert summary(draft)[0][1:3] == (Decimal("-1.000"), Decimal("300.00"))


# REQ-003-D166
def test_an_e_invoice_with_neither_lines_nor_net_total_waits() -> None:
    with pytest.raises(MappingError) as refused:
        to_draft(invoice(lines=(), totals=None), PRECISIONS)
    assert str(refused.value) == "The e-invoice has neither lines nor a total without VAT"
    assert (refused.value.term, refused.value.field) == ("BG-25", "Items")


def test_an_e_invoice_with_lines_has_no_such_note() -> None:
    assert to_draft(invoice(), PRECISIONS).notes == ()


# REQ-003-D166
def test_a_vat_group_without_its_taxable_amount_waits_naming_it_and_no_row() -> None:
    groups = (
        VatBreakdown(category_code="S", rate=Decimal("19.00"), taxable_amount=Decimal("200.00")),
        VatBreakdown(category_code="S", rate=Decimal("7.00")),
    )
    with pytest.raises(MappingError) as refused:
        to_draft(invoice(lines=(), vat_breakdown=groups), PRECISIONS)
    assert str(refused.value) == "A group of the VAT breakdown, S 7, states no taxable amount"
    assert (refused.value.term, refused.value.field, refused.value.row) == ("BT-116", "Rate", None)


def test_an_amount_the_rate_field_cant_hold_names_no_row() -> None:
    group = VatBreakdown(category_code="S", rate=Decimal(19), taxable_amount=Decimal("100.005"))
    with pytest.raises(MappingError) as refused:
        to_draft(invoice(lines=(), vat_breakdown=(group,)), PRECISIONS)
    assert (refused.value.term, refused.value.row) == ("BT-116", None)


# REQ-003-D167
def test_a_line_of_the_totals_writes_the_invoice_number_once() -> None:
    (line_of_totals,) = to_draft(invoice(number="R<A1", lines=()), PRECISIONS).lines
    # As the fields keep text: a Data field with `<` before a letter as `&lt;`, HTML escaped.
    assert line_of_totals.item_name == "Invoice R&lt;A1, net total"
    assert line_of_totals.description == "Invoice R&lt;A1, net total"


# REQ-003-D168
def test_a_finding_on_a_groups_taxable_amount_names_the_rate_without_lines() -> None:
    assert term_labels(["BT-116"]) == []
    assert term_labels(["BT-116"], without_lines=True) == ["Rate (Purchase Invoice Item)"]
