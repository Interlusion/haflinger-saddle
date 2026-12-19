"""The fields of a sales invoice and its tables that the mapping reads, by the labels ERPNext's
forms give them, and the fields the app adds."""

from haflinger_saddle.texts import N_

# The app's fields on the sales invoice (REQ-002-PRS-F001, REQ-002-PRS-F008, REQ-002-PRS-F009).
PROFILE = "haflinger_e_invoice_profile"
DELIVERY_DATE = "haflinger_delivery_date"
BUYER_REFERENCE = "haflinger_buyer_reference"
# The company's tax number, the Steuernummer, a field the app adds (REQ-002-PRS-F017).
TAX_NUMBER = "haflinger_tax_number"
# The labels of the fields the mapping reads, as ERPNext's forms show them, which a refusal names
# (REQ-001-PRS-F004); a field of another record than the invoice names its record.
LABELS = {
    "name": N_("Name"),
    "posting_date": N_("Posting Date"),
    "is_return": N_("Is Return (Credit Note)"),
    "return_against": N_("Return Against"),
    # The label ERPNext's form gives "Return Against" on a debit note.
    "adjustment_against": N_("Adjustment Against"),
    "currency": N_("Currency"),
    "due_date": N_("Payment Due Date"),
    BUYER_REFERENCE: N_("Buyer reference"),
    "po_no": N_("Customer's Purchase Order"),
    "customer": N_("Customer"),
    "company_tax_id": N_("Company Tax ID"),
    "company_address": N_("Company Address Name"),
    "company_contact_person": N_("Company Contact Person"),
    "customer_name": N_("Customer Name"),
    "tax_id": N_("Tax Id"),
    "customer_address": N_("Customer Address"),
    "contact_person": N_("Contact Person"),
    "shipping_address_name": N_("Shipping Address Name"),
    DELIVERY_DATE: N_("Delivery date"),
    "from_date": N_("From Date"),
    "to_date": N_("To Date"),
    "net_total": N_("Net Total"),
    "total_taxes_and_charges": N_("Total Taxes and Charges"),
    "taxes_and_charges": N_("Sales Taxes and Charges Template"),
    "grand_total": N_("Grand Total"),
    "rounding_adjustment": N_("Rounding Adjustment"),
    "is_pos": N_("Include Payment (POS)"),
    "paid_amount": N_("Paid Amount"),
    "change_amount": N_("Change Amount"),
    "conversion_rate": N_("Exchange Rate"),
    "party_account_currency": N_("Party Account Currency"),
    "is_debit_note": N_("Is Rate Adjustment Entry (Debit Note)"),
    "is_cash_or_non_trade_discount": N_("Is Cash or Non Trade Discount"),
    "write_off_amount": N_("Write Off Amount"),
    "discount_amount": N_("Additional Discount Amount"),
}
# The labels of the fields of the invoice's items and taxes.
SALES_ORDER = N_("Sales Order")
ITEM_LABELS = {
    "idx": N_("No."),
    "qty": N_("Quantity"),
    "rate": N_("Rate"),
    "amount": N_("Amount"),
    "net_amount": N_("Net Amount"),
    "item_name": N_("Item Name"),
    "description": N_("Description"),
    "item_code": N_("Item"),
    "item_tax_rate": N_("Item Tax Rate"),
    "item_tax_template": N_("Item Tax Template"),
}
TAX_LABELS = {
    "account_head": N_("Account Head"),
    "rate": N_("Tax Rate"),
    "charge_type": N_("Type"),
    "included_in_print_rate": N_("Is this Tax included in Basic Rate?"),
    "base_tax_amount_after_discount_amount": N_(
        "Tax Amount After Discount Amount (Company Currency)"
    ),
}
# The labels of the fields of the invoice's payment schedule and POS payments.
SCHEDULE_LABELS = {
    "mode_of_payment": N_("Mode of Payment (Payment Schedule)"),
    "discount_type": N_("Discount Type (Payment Schedule)"),
    "discount": N_("Discount (Payment Schedule)"),
    "discount_date": N_("Discount Date (Payment Schedule)"),
}
PAYMENT_LABELS = {
    "mode_of_payment": N_("Mode of Payment (Sales Invoice Payment)"),
    "amount": N_("Amount (Sales Invoice Payment)"),
}
_ADVANCE_LABELS = {"allocated_amount": N_("Allocated amount (Sales Invoice Advance)")}
TABLE_LABELS = {
    "invoice": LABELS,
    "items": ITEM_LABELS,
    "taxes": TAX_LABELS,
    "payment_schedule": SCHEDULE_LABELS,
    "payments": PAYMENT_LABELS,
    "advances": _ADVANCE_LABELS,
}
ITEMS, TAXES = N_("Items"), N_("Sales Taxes and Charges")
PAYMENTS, ADVANCES = N_("Sales Invoice Payment"), N_("Sales Invoice Advance")
ITEM = N_("Sales Invoice Item")
# The app's setting the mode of payment comes from where the invoice names none.
DEFAULT_MODE_OF_PAYMENT = N_("Default mode of payment (Haflinger Saddle Settings)")
PROFILE_LABEL = N_("E-invoice profile")
PAYMENT_SCHEDULE = N_("Payment Schedule")
