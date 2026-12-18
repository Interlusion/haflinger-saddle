"""A sales invoice and the records it reads, gathered from ERPNext for the mapping
(REQ-002-PRS-F010).

Each document goes to the mapping as `as_dict()` gives it, with what only ERPNext can look up
already looked up: the codes of the addresses' countries, each line's unit code, VAT category
and exemption reason (REQ-001-PRS-F002, REQ-001-PRS-F003), the payment means code of the mode
of payment (REQ-002-PRS-F014), the bank account ERPNext proposes for the customer, and the
precision of each number field the mapping reads, as ERPNext gives it for this invoice. A
record that lacks its code is refused here, naming its row.
"""

from collections.abc import Mapping
from typing import cast

import frappe
from erpnext.accounts.doctype.bank_account.bank_account import get_default_company_bank_account
from frappe.model.document import Document
from frappe.utils import get_fullname

from haflinger_saddle import codes, invoice_fields
from haflinger_saddle.mapping.decimals import DEFAULT_ROUNDING
from haflinger_saddle.mapping.sales_invoice import (
    NUMBER_FIELDS,
    AddressRecord,
    BankAccountRecord,
    LineCodes,
    Records,
    mode_of_payment,
)

_SALES_INVOICE = "Sales Invoice"


def _label(doctype: str, fieldname: str) -> str:
    return frappe.get_meta(doctype).get_label(fieldname)


def _address(invoice: Document, fieldname: str, term: str) -> AddressRecord | None:
    """The address the invoice names in the field, with its country's code."""
    name = invoice.get(fieldname)
    if not name:
        return None
    address = frappe.get_doc("Address", name)
    return AddressRecord(
        address=address.as_dict(),
        country_code=codes.country_code(
            address.country, term=term, field=_label(_SALES_INVOICE, fieldname)
        ),
    )


def _line_codes(invoice: Document) -> list[LineCodes]:
    """Each line's unit code, VAT category and exemption reason, in the order of the lines; each
    unit and tax template looked up once, as most lines share them. A line's item tax template
    counts only where one of its accounts is among the invoice's tax rows, as ERPNext then
    charges its rate, or where the invoice has no taxes and charges template
    (REQ-001-PRS-F003). A refusal names the first line it concerns."""
    unit_label = _label("Sales Invoice Item", "uom")
    units: dict[str, str] = {}
    templates: dict[tuple[str, str], tuple[str, tuple[str, str] | None]] = {}
    tax_accounts = {tax.account_head for tax in invoice.get("taxes") or ()}
    applies: dict[str, bool] = {}
    lines: list[LineCodes] = []
    for number, item in enumerate(invoice.get("items"), 1):
        if item.uom not in units:
            units[item.uom] = codes.unit_code(item.uom, term="BT-130", field=unit_label, row=number)
        item_template = item.item_tax_template
        if item_template and item_template not in applies:
            accounts = frappe.get_all(
                "Item Tax Template Detail",
                filters={"parent": item_template, "parenttype": codes.ITEM_TAX_TEMPLATE},
                pluck="tax_type",
            )
            # Without a taxes and charges template, nothing else gives the category.
            applies[item_template] = not invoice.get("taxes_and_charges") or not (
                tax_accounts.isdisjoint(accounts)
            )
        key = codes.line_tax_template(
            _SALES_INVOICE,
            invoice.get("taxes_and_charges"),
            item_template if item_template and applies[item_template] else None,
            row=number,
        )
        if key not in templates:
            doctype, template = key
            label = (
                _label("Sales Invoice Item", "item_tax_template")
                if doctype == codes.ITEM_TAX_TEMPLATE
                else _label(_SALES_INVOICE, "taxes_and_charges")
            )
            templates[key] = (
                codes.vat_category(doctype, template, term="BT-151", field=label, row=number),
                codes.exemption_reason(doctype, template, term="BT-121", field=label, row=number),
            )
        category, reason = templates[key]
        lines.append(
            LineCodes(
                unit_code=units[item.uom],
                vat_category=category,
                exemption_reason_code=reason[0] if reason else None,
                exemption_reason=reason[1] if reason else None,
                from_item_template=key[0] == codes.ITEM_TAX_TEMPLATE,
            )
        )
    return lines


def _precision(invoice: Document, table: str, name: str) -> int:
    precision = invoice.precision(name, None if table == "invoice" else table)
    if precision is None:
        msg = f"{name} of {table} is no number field ERPNext gives a precision for"
        raise TypeError(msg)
    return precision


def _precisions(invoice: Document) -> dict[str, dict[str, int]]:
    """The precision of each field the mapping reads, as ERPNext gives it for this invoice: a
    currency field's by the currency its field names, such as the invoice's, the company's or
    the receivable account's."""
    return {
        table: {name: _precision(invoice, table, name) for name in fields}
        for table, fields in NUMBER_FIELDS.items()
    }


def _bank_account(invoice: Document) -> BankAccountRecord | None:
    """The bank account ERPNext proposes for the customer: the customer's "Company Bank
    Account", where it is the company's and isn't disabled, else the company's default bank
    account that isn't disabled; with its bank's SWIFT number."""
    name = get_default_company_bank_account(invoice.company, "Customer", invoice.customer)
    if not name:
        return None
    account = frappe.get_doc("Bank Account", name)
    swift_number = (
        frappe.db.get_value("Bank", account.bank, "swift_number") if account.bank else None
    )
    return BankAccountRecord(account=account.as_dict(), swift_number=swift_number)


def _contact(name: str | None) -> Mapping[str, object] | None:
    """The Contact `name`, as it holds its e-mail address and phone now; None where there is
    none."""
    if not name or not frappe.db.exists("Contact", name):
        return None
    return frappe.get_doc("Contact", name).as_dict()


def sales_invoice_records(
    invoice: Document, *, profile: str, default_mode_of_payment: str | None
) -> Records:
    """What the mapping reads of the sales invoice, for the e-invoice profile given, with the
    mode of payment `default_mode_of_payment` where the invoice names none (REQ-002-PRS-F014);
    the user who submits is the session's, and none where that is the Administrator."""
    values = cast("Mapping[str, object]", invoice.as_dict())
    precisions = _precisions(invoice)
    mode = mode_of_payment(values, precisions, default_mode_of_payment)
    contact = invoice.get("company_contact_person")
    customer = frappe.get_doc("Customer", invoice.customer)
    # The invoice a return or a debit note returns against or adjusts (BT-25, BT-26).
    returned = (
        invoice.get("return_against")
        if invoice.get("is_return") or invoice.get("is_debit_note")
        else None
    )
    return Records(
        # As ERPNext rounds a tax row (REQ-002-PRS-F022).
        rounding=frappe.get_system_settings("rounding_method") or DEFAULT_ROUNDING,
        round_row_wise=bool(frappe.get_single_value("Accounts Settings", "round_row_wise_tax")),
        delivery_period=invoice_fields.delivery_period(invoice),
        invoice=values,
        profile=profile,
        company=frappe.get_doc("Company", invoice.company).as_dict(),
        company_address=_address(invoice, "company_address", "BT-40"),
        customer_address=_address(invoice, "customer_address", "BT-55"),
        shipping_address=_address(invoice, "shipping_address_name", "BT-80"),
        company_contact=_contact(contact),
        # The Administrator, as whom a scheduled job such as Auto Repeat's submits, means nothing
        # to the customer: the mapping gives the company's name instead.
        submitted_by=(
            None if frappe.session.user == "Administrator" else get_fullname(frappe.session.user)
        ),
        customer=customer.as_dict(),
        buyer_contact=_contact(invoice.get("contact_person")),
        customer_contact=_contact(customer.get("customer_primary_contact")),
        customer_naming=frappe.db.get_single_value("Selling Settings", "cust_master_name")
        or "Customer Name",
        returned_invoice=(
            frappe.db.get_value(_SALES_INVOICE, returned, ["posting_date"], as_dict=True)
            if returned
            else None
        ),
        line_codes=_line_codes(invoice),
        means_code=(
            codes.payment_means_code(mode.name, term="BT-81", field=mode.field, row=mode.row)
            if mode
            else None
        ),
        bank_account=_bank_account(invoice),
        precisions=precisions,
    )
