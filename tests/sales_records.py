"""A sales invoice's records as the Frappe layer gathers them, for the tests of its mapping:
`records` gives a complete invoice, each test changing what it is about."""

from collections.abc import Mapping
from datetime import date
from typing import Any, cast

from haflinger_saddle.mapping.sales_invoice import (
    BUYER_REFERENCE,
    DELIVERY_DATE,
    AddressRecord,
    BankAccountRecord,
    LineCodes,
    Records,
)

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


def address(values: Mapping[str, object], country_code: str) -> AddressRecord:
    return AddressRecord(address=values, country_code=country_code)


VAT_19 = "1776 - Umsatzsteuer 19 % - EX"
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


def billed_to(email: str | None) -> AddressRecord:
    """The customer address of `records`, with `email` as its Email Address."""
    return address({**CUSTOMER_ADDRESS, "email_id": email}, "at")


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


COMPANY = {
    "company_name": "Example GmbH",
    "email": "rechnung@example.com",
    "phone_no": "+49 30 1234567",
    "default_currency": "EUR",
}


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
