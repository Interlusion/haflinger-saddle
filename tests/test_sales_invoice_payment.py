"""The payment of the sales invoice mapped (REQ-002-PRS-F020), its mode of payment
(REQ-002-PRS-F014) and Skonto (REQ-002-PRS-F016)."""

from datetime import date
from decimal import Decimal

import pytest
from haflinger import (
    CreditTransfer,
    PaymentInstructions,
    Skonto,
    read_skonto,
    write_cii,
)

from haflinger_saddle.mapping.errors import MappingError
from haflinger_saddle.mapping.sales_invoice import (
    DEFAULT_MODE_OF_PAYMENT,
    BankAccountRecord,
    ModeOfPayment,
    mode_of_payment,
    to_invoice,
)
from tests.sales_records import (
    BIC,
    IBAN,
    NUMBER,
    PRECISIONS,
    VAT_19,
    grand_total_discount,
    line,
    records,
    tax,
)

# The payment (REQ-002-PRS-F020, BG-16)


# REQ-002-D105
# REQ-002-D059: BT-9, BT-20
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


# REQ-002-D061
def test_payment_to_a_bank_account_states_the_iban() -> None:
    # The means code 42, as for a "Bank" mode of payment.
    instructions = to_invoice(records(means_code="42")).payment_instructions
    assert instructions is not None
    (transfer,) = instructions.credit_transfers
    assert transfer.account_id == "DE79000000001234567890"  # BT-84


# REQ-002-D059: BT-81, BT-83, BT-84, BT-86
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


# REQ-002-D059: BT-84, BT-86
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


def test_a_bic_without_an_iban_states_no_account() -> None:
    # The official rules then report the account missing (BR-61).
    assert to_invoice(
        records(bank_account=BankAccountRecord(account={"iban": None}, swift_number=BIC))
    ).payment_instructions == PaymentInstructions(means_code="58", remittance_information=NUMBER)


# REQ-002-D061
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


# REQ-002-D060
# REQ-002-D059: BT-83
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


# REQ-002-D085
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


# REQ-002-D086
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


# REQ-002-D087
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


# REQ-002-D088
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


# REQ-002-D098
def test_skonto_follows_the_terms_description() -> None:
    schedule = [schedule_row(discount=2.0, discount_date=date(2026, 12, 8))]
    terms = to_invoice(records(invoice={"payment_schedule": schedule})).payment_terms
    assert terms == "Zahlbar innerhalb von 30 Tagen\n#SKONTO#TAGE=10#PROZENT=2.00#"  # BT-20
    assert read_skonto(terms) == (Skonto(days=10, percent=Decimal("2.00")),)


# REQ-002-D099
def test_skontos_days_count_from_the_posting_date_to_the_discount_date() -> None:
    # 10 days after the end of the invoice month, as ERPNext derives the discount date.
    schedule = [schedule_row(discount=2.0, discount_date="2026-12-10")]
    terms = to_invoice(records(invoice={"payment_schedule": schedule})).payment_terms
    assert read_skonto(terms) == (Skonto(days=12, percent=Decimal(2)),)


# REQ-002-D100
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


# REQ-002-D100
def test_skonto_after_a_rounding_names_the_grand_total_as_its_base_amount() -> None:
    schedule = [schedule_row(payment_amount=262.0, discount=2.0, discount_date=date(2026, 12, 8))]
    terms = to_invoice(
        records(invoice={"rounding_adjustment": 0.2, "payment_schedule": schedule})
    ).payment_terms
    assert terms == (
        "Zahlbar innerhalb von 30 Tagen\n#SKONTO#TAGE=10#PROZENT=2.00#BASISBETRAG=261.80#"
    )


# REQ-002-D101
def test_no_skonto_where_nothing_is_due() -> None:
    # ERPNext grants no discount on a row with nothing outstanding.
    schedule = [schedule_row(payment_amount=0.0, discount=2.0, discount_date=date(2026, 12, 8))]
    advances = [{"allocated_amount": 261.8}]
    terms = to_invoice(
        records(invoice={"advances": advances, "payment_schedule": schedule})
    ).payment_terms
    assert terms == "Zahlbar innerhalb von 30 Tagen"


# REQ-002-D102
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


# REQ-002-D104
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


# REQ-002-D104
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


@pytest.mark.parametrize("profile", ["EN 16931", "XRechnung"])
def test_the_invoice_with_skonto_is_written_in_both_profiles(profile: str) -> None:
    schedule = [schedule_row(discount=2.0, discount_date=date(2026, 12, 8))]
    invoice = to_invoice(records(profile=profile, invoice={"payment_schedule": schedule}))
    assert write_cii(invoice, timeout=60).startswith(b"<?xml")


def test_skonto_on_a_grand_total_discount_has_no_base_amount() -> None:
    # The amount due is the grand total ERPNext takes the percentage of.
    schedule = [schedule_row(payment_amount=290.96, discount=2.0, discount_date=date(2026, 12, 8))]
    terms = to_invoice(grand_total_discount(invoice={"payment_schedule": schedule})).payment_terms
    assert terms == "Zahlbar innerhalb von 30 Tagen\n#SKONTO#TAGE=10#PROZENT=2.00#"
