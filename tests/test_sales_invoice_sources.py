"""The field each term of the sales invoice comes from: named for a finding (REQ-001-PRS-F004), and
where the draft's check leads (REQ-002-PRS-F018)."""

from datetime import date
from typing import Any, cast

import pytest

from haflinger_saddle.mapping.errors import MappingError, Text
from haflinger_saddle.mapping.sales_invoice import (
    BUYER_REFERENCE,
    PROFILE,
    TAX_NUMBER,
    BankAccountRecord,
    Records,
    Target,
    invoice_refusal_target,
    refusal_target,
    term_labels,
    term_targets,
    to_invoice,
)
from tests.sales_records import (
    BIC,
    COMPANY,
    IBAN,
    NUMBER,
    VAT_19,
    billed_to,
    codes,
    default_lines,
    line,
    records,
    referenced,
    tax,
)

# The fields the terms come from, for the findings (REQ-001-PRS-F004)


def test_a_debit_notes_reference_is_named_as_its_form_names_it() -> None:
    debit_note = records(
        invoice={"is_debit_note": 1, "return_against": "ACC-SINV-2026-00000"},
        returned_invoice={"posting_date": date(2026, 10, 30)},
    )
    assert term_labels(debit_note)["BT-25"] == "Adjustment Against"
    assert term_labels(records())["BT-25"] == "Return Against"


def test_the_period_of_delivery_notes_names_no_field() -> None:
    notes = (date(2026, 11, 3), date(2026, 11, 5))
    labels = term_labels(records(delivery_period=notes))
    assert "BT-73" not in labels
    assert "BT-74" not in labels
    own = {"from_date": date(2026, 11, 1), "to_date": date(2026, 11, 30)}
    assert term_labels(records(invoice=own, delivery_period=notes))["BT-73"] == "From Date"


# REQ-001-D030
# REQ-002-D061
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


# REQ-002-D075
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


# REQ-001-D027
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


# REQ-002-D120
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


# The fields the draft's check leads to (REQ-002-PRS-F018)


# REQ-002-D115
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


# REQ-002-D115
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


# REQ-002-D124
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
