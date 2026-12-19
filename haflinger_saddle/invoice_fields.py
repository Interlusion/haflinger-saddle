"""The app's fields on the company, the customer and the sales invoice, and its settings for
them: the e-invoice profile (REQ-002-PRS-F001), the delivery date (REQ-002-PRS-F008), the buyer
reference (REQ-002-PRS-F009), the default mode of payment (REQ-002-PRS-F014) and the company's
tax number (REQ-002-PRS-F017).

In the form, choosing the customer gives its profile and buyer reference (`customer_values`).
The rules run when a sales invoice is validated, at each save and at submit, after ERPNext's
own, which may move the posting date to the day of the save: a new invoice without a buyer
reference gets the customer's; a profile still empty at submit gets the customer's, else None
for an individual and the setting's for any other; and the delivery date follows the invoice a
return or a debit note is against, the delivery notes or the posting date until the operator
changes or clears it. A copy, Auto Repeat's included, takes neither the profile nor the buyer
reference over (`no_copy`), so that it follows the customer as it is then; an amendment, which
Frappe's Amend makes with every field, keeps them.

A hidden field keeps the date the delivery date would follow, set at each save: a delivery
date that differs from the one it held at the last save is the operator's, and so is one given
at insert, but not one a copy brings with that field, as Frappe's `copy_doc` copies it. The
form clears both on an amendment, whose date the operator may then change before saving.
"""

from datetime import date

import frappe
from frappe.model.document import Document
from frappe.utils import getdate

from haflinger_saddle.mapping.sales_invoice import (
    BUYER_REFERENCE,
    DELIVERY_DATE,
    PROFILE,
    TAX_NUMBER,
)
from haflinger_saddle.texts import N_

SETTINGS = "Haflinger Saddle Settings"
DEFAULT_PROFILE = "default_e_invoice_profile"
DEFAULT_MODE_OF_PAYMENT = "default_mode_of_payment"
REFUSE_WITHOUT_ZUGFERD_PDF = "refuse_without_zugferd_pdf"
# The delivery date the invoice's field last followed, hidden.
DELIVERY_DATE_FOLLOWED = "haflinger_delivery_date_followed"
NO_E_INVOICE = "None"
_PROFILES = "\nEN 16931\nXRechnung\nNone"


# The customer's tab of the app's fields (REQ-002-PRS-F001).
CUSTOMER_TAB = "haflinger_e_invoice_tab"

# The custom fields, with the app's module added by `haflinger_saddle.install`.
CUSTOM_FIELDS = {
    "Company": [
        {
            "fieldname": TAX_NUMBER,
            "fieldtype": "Data",
            "label": N_("Tax number"),
            "description": N_(
                "The Steuernummer, such as 12/345/67890. The e-invoice states it beside the VAT ID "
                "in Tax ID, and instead of it on an invoice not subject to VAT."
            ),
            "insert_after": "tax_id",
        },
    ],
    "Customer": [
        # A tab of their own: after a section, ERPNext's form shows them on its Items tab.
        {
            "fieldname": CUSTOMER_TAB,
            "fieldtype": "Tab Break",
            "label": N_("E-Invoice"),
            "insert_after": "tax_withholding_category",
        },
        {
            "fieldname": PROFILE,
            "fieldtype": "Select",
            "label": N_("E-invoice profile"),
            "options": _PROFILES,
            # Each profile's choices, in full in each description, which is translated whole.
            "description": N_(
                "The e-invoice this customer accepts. EN 16931: a ZUGFeRD PDF, a readable invoice "
                "with the XML inside, for businesses. XRechnung: the XML alone, as German public "
                "buyers require. None: no e-invoice, as for consumers and buyers abroad. Empty: "
                "None for an individual, else the default in Haflinger Saddle Settings."
            ),
            "insert_after": CUSTOMER_TAB,
        },
        {
            "fieldname": BUYER_REFERENCE,
            "fieldtype": "Data",
            "label": N_("Buyer reference"),
            "description": N_("For a public buyer, its Leitweg-ID, which XRechnung requires."),
            "insert_after": PROFILE,
        },
    ],
    "Sales Invoice": [
        {
            # Not taken over by a copy, nor by Auto Repeat: it follows the customer then.
            "fieldname": PROFILE,
            "fieldtype": "Select",
            "label": N_("E-invoice profile"),
            "options": _PROFILES,
            "description": N_(
                "The e-invoice made at submit, from the customer's. EN 16931: a ZUGFeRD PDF, a "
                "readable invoice with the XML inside, for businesses. XRechnung: the XML alone, "
                "as German public buyers require. None: no e-invoice, as for consumers and buyers "
                "abroad."
            ),
            "insert_after": "tax_id",
            "print_hide": 1,
            "no_copy": 1,
        },
        {
            "fieldname": BUYER_REFERENCE,
            "fieldtype": "Data",
            "label": N_("Buyer reference"),
            "insert_after": PROFILE,
            "no_copy": 1,
        },
        {
            # Not taken over by a copy, an amendment or Auto Repeat.
            "fieldname": DELIVERY_DATE,
            "fieldtype": "Date",
            "label": N_("Delivery date"),
            "description": N_(
                "The date of supply the e-invoice states. Until you change or clear it: for a "
                "return or a debit note, the delivery date of the invoice it is against; else the "
                "latest posting date of the delivery notes the lines come from; else the posting "
                "date."
            ),
            "insert_after": "due_date",
            "no_copy": 1,
        },
        {
            "fieldname": DELIVERY_DATE_FOLLOWED,
            "fieldtype": "Date",
            "label": N_("Delivery date followed"),
            "insert_after": DELIVERY_DATE,
            "hidden": 1,
            "read_only": 1,
            "no_copy": 1,
            "print_hide": 1,
        },
    ],
}


def profile_for(customer: str | None) -> str:
    """The customer's profile; where it has none, None for an individual and the setting's for
    any other."""
    values = (
        frappe.db.get_value("Customer", customer, [PROFILE, "customer_type"], as_dict=True)
        if customer
        else None
    )
    if values and values.get(PROFILE):
        return values[PROFILE]
    if values and values.customer_type == "Individual":
        return NO_E_INVOICE
    return frappe.db.get_single_value(SETTINGS, DEFAULT_PROFILE) or NO_E_INVOICE


@frappe.whitelist()
def customer_values(customer: str) -> dict[str, str | None]:
    """The profile and buyer reference a sales invoice takes when the operator chooses the
    customer in the form."""
    # As ERPNext's own party details: a role that may only select customers may choose one.
    ptype = "select" if frappe.only_has_select_perm("Customer") else "read"
    frappe.has_permission("Customer", ptype, customer, throw=True)
    return {
        PROFILE: profile_for(customer),
        BUYER_REFERENCE: frappe.db.get_value("Customer", customer, BUYER_REFERENCE) or None,
    }


def default_mode_of_payment() -> str | None:
    """The mode of payment of an e-invoice whose invoice names none (REQ-002-PRS-F014)."""
    return frappe.db.get_single_value(SETTINGS, DEFAULT_MODE_OF_PAYMENT) or None


def zugferd_pdf_required() -> bool:
    """Whether a submit without the ZUGFeRD PDF is refused (REQ-002-PRS-F005)."""
    return bool(frappe.db.get_single_value(SETTINGS, REFUSE_WITHOUT_ZUGFERD_PDF))


def _derived_delivery_date(doc: Document) -> date | None:
    """For a return or a debit note, the delivery date of the invoice it returns against or
    adjusts, where that has one; else the latest posting date of the submitted delivery notes the
    lines come from; else the posting date."""
    against = (
        doc.get("return_against") if doc.get("is_return") or doc.get("is_debit_note") else None
    )
    named = frappe.db.get_value("Sales Invoice", against, DELIVERY_DATE) if against else None
    if named:
        return getdate(named)
    latest = max(_delivery_note_dates(doc), default=None) or doc.get("posting_date")
    return getdate(latest) if latest else None


def delivery_period(doc: Document) -> tuple[date, date] | None:
    """The earliest and latest posting date of the submitted delivery notes the lines come from,
    where they differ (REQ-002-PRS-F008)."""
    dates = _delivery_note_dates(doc)
    return (min(dates), max(dates)) if len(dates) > 1 else None


def _delivery_note_dates(doc: Document) -> set[date]:
    """The posting dates of the submitted delivery notes the invoice's lines come from."""
    notes = {item.delivery_note for item in doc.get("items") if item.get("delivery_note")}
    if not notes:
        return set()
    return {
        getdate(posting_date)
        for posting_date in frappe.get_all(
            "Delivery Note",
            filters={"name": ["in", sorted(notes)], "docstatus": 1},
            pluck="posting_date",
        )
    }


def _same_date(a: object, b: object) -> bool:
    return (getdate(a) if a else None) == (getdate(b) if b else None)


def _set_delivery_date(doc: Document) -> None:
    current = doc.get(DELIVERY_DATE)
    followed = doc.get(DELIVERY_DATE_FOLLOWED)
    # A new invoice with the hidden field set is a copy.
    follows = (not current or bool(followed)) if doc.is_new() else _same_date(current, followed)
    derived = _derived_delivery_date(doc)
    doc.set(DELIVERY_DATE_FOLLOWED, derived)
    if follows:
        doc.set(DELIVERY_DATE, derived)


def validate(doc: Document, method: str | None = None) -> None:
    """The sales invoice's buyer reference, profile and delivery date, at each save and at
    submit; nothing before the app's fields exist, as while the migrate that adds them runs."""
    if not frappe.get_meta(doc.doctype).has_field(PROFILE):
        return
    if doc.is_new() and not doc.get(BUYER_REFERENCE) and doc.get("customer"):
        doc.set(BUYER_REFERENCE, frappe.db.get_value("Customer", doc.customer, BUYER_REFERENCE))
    if getattr(doc, "_action", None) == "submit":
        doc.update(taken_at_submit(doc))
    _set_delivery_date(doc)


def taken_at_submit(doc: Document) -> dict[str, object]:
    """What an invoice still without them takes at submit, as one inserted without validation:
    from its customer its profile and its buyer reference (REQ-002-PRS-F001, REQ-002-PRS-F009),
    and its delivery date, where it follows (REQ-002-PRS-F008)."""
    values: dict[str, object] = {}
    current, followed = doc.get(DELIVERY_DATE), doc.get(DELIVERY_DATE_FOLLOWED)
    if not current and not followed:
        derived = _derived_delivery_date(doc)
        values[DELIVERY_DATE] = values[DELIVERY_DATE_FOLLOWED] = derived
    if not doc.get(PROFILE):
        values[PROFILE] = profile_for(doc.get("customer"))
    customer = doc.get("customer")
    reference = customer and frappe.db.get_value("Customer", customer, BUYER_REFERENCE)
    if reference and not doc.get(BUYER_REFERENCE):
        values[BUYER_REFERENCE] = reference
    return values
