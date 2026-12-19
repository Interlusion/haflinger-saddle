"""A sales invoice mapped to Haflinger's model (REQ-002-PRS-F010), in parts.

The Frappe layer gathers the sales invoice and the records it reads into `Records`, and
`to_invoice` maps them to Haflinger's `Invoice`.

- `labels`: the fields of the invoice and its tables, as ERPNext's forms label them
- `records`: what the mapping takes, and its values read: texts, dates, numbers, ticks
- `lines`: the lines, with what the totals need of each
- `totals`: the allowances, the totals and the VAT breakdown
- `parties`: the seller, the buyer and the delivery
- `payment`: the payment terms, the mode of payment and the payment instructions
- `invoice`: the invoice put together, its references, and the cases refused
- `sources`: the field each term comes from, which a message names and leads to; a part that
  takes a term from another field changes it here too
"""

from haflinger_saddle.mapping.sales_invoice.invoice import to_invoice
from haflinger_saddle.mapping.sales_invoice.labels import (
    BUYER_REFERENCE,
    DEFAULT_MODE_OF_PAYMENT,
    DELIVERY_DATE,
    PROFILE,
    TAX_NUMBER,
)
from haflinger_saddle.mapping.sales_invoice.parties import check_seller_named
from haflinger_saddle.mapping.sales_invoice.payment import ModeOfPayment, mode_of_payment
from haflinger_saddle.mapping.sales_invoice.records import (
    NUMBER_FIELDS,
    AddressRecord,
    BankAccountRecord,
    LineCodes,
    Records,
)
from haflinger_saddle.mapping.sales_invoice.sources import (
    COPIED_FIELDS,
    Target,
    invoice_refusal_target,
    refusal_target,
    term_labels,
    term_targets,
)

__all__ = [
    "BUYER_REFERENCE",
    "COPIED_FIELDS",
    "DEFAULT_MODE_OF_PAYMENT",
    "DELIVERY_DATE",
    "NUMBER_FIELDS",
    "PROFILE",
    "TAX_NUMBER",
    "AddressRecord",
    "BankAccountRecord",
    "LineCodes",
    "ModeOfPayment",
    "Records",
    "Target",
    "check_seller_named",
    "invoice_refusal_target",
    "mode_of_payment",
    "refusal_target",
    "term_labels",
    "term_targets",
    "to_invoice",
]
