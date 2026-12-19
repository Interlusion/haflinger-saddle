"""The field each term of a sales invoice is read from, so that a refusal or a finding names it
(REQ-001-PRS-F004) and leads to it (REQ-002-PRS-F018)."""

from collections.abc import Callable, Mapping
from typing import NamedTuple

from haflinger_saddle.mapping.addresses import LABELS as ADDRESS_LABELS
from haflinger_saddle.mapping.errors import MappingError
from haflinger_saddle.mapping.sales_invoice.invoice import invoicing_period
from haflinger_saddle.mapping.sales_invoice.labels import (
    ADVANCES,
    BUYER_REFERENCE,
    DEFAULT_MODE_OF_PAYMENT,
    DELIVERY_DATE,
    ITEM,
    ITEM_LABELS,
    ITEMS,
    LABELS,
    PAYMENT_LABELS,
    PAYMENT_SCHEDULE,
    PAYMENTS,
    PROFILE,
    PROFILE_LABEL,
    SALES_ORDER,
    SCHEDULE_LABELS,
    TABLE_LABELS,
    TAX_NUMBER,
    TAXES,
)
from haflinger_saddle.mapping.sales_invoice.lines import MappedLine, mapped_lines
from haflinger_saddle.mapping.sales_invoice.parties import (
    BILLING_EMAIL,
    COMPANY,
    COMPANY_EMAIL,
    COMPANY_PHONE,
    CONTACT_NUMBERS,
    CONTACT_PERSON_EMAILS,
    CUSTOMER_EMAIL,
    PERSON_MOBILE,
    PERSON_NAME,
    PERSON_NUMBERS,
    PERSON_PHONE,
    PRIMARY_CONTACT_EMAILS,
    REGISTER_NUMBER,
    SUPPLIER_NUMBERS,
    TAX_NUMBER_LABEL,
    buyer_email,
    contact_email,
    contact_phone,
    deliver_to_field,
    person_phone,
    seller_point,
    supplier_number,
)
from haflinger_saddle.mapping.sales_invoice.records import (
    BankAccountRecord,
    Records,
    against_label,
    text_of,
)
from haflinger_saddle.mapping.sales_invoice.totals import (
    EXEMPTION_CATEGORIES,
    OWN_REASON,
    OWN_REASON_LABEL,
    own_exemption_reason,
    states_no_reason,
    takes_own_reason,
    vat_groups,
)
from haflinger_saddle.texts import N_

# The terms read from one field of the invoice, by that field (REQ-001-PRS-F004).
_INVOICE_TERMS = {
    "BT-2": "posting_date",
    "BT-3": "is_return",
    "BT-5": "currency",
    "BT-9": "due_date",
    "BT-10": BUYER_REFERENCE,
    "BT-13": "po_no",
    "BT-25": "return_against",
    "BT-31": "company_tax_id",
    "BT-32": "company_tax_id",
    "BT-44": "customer_name",
    "BT-46": "customer",
    "BT-48": "tax_id",
    "BT-72": DELIVERY_DATE,
    "BT-73": "from_date",
    "BT-74": "to_date",
    "BT-109": "net_total",
    "BT-110": "total_taxes_and_charges",
}
# BT-84 and BG-17 where ERPNext proposes no bank account: the customer's, else the company's
# account marked both default and company account (ERPNext's get_default_company_bank_account).
_NO_BANK_ACCOUNT = N_(
    "Company Bank Account (Customer) or Is Default Account and Is Company Account (Bank Account)"
)
# The terms read from one field of another record, by that field's label.
_RECORD_TERMS = {
    "BT-6": N_("Default Currency (Company)"),
    "BT-24": PROFILE_LABEL,
    "BT-27": COMPANY,
    "BT-14": SALES_ORDER,
    "BT-34": COMPANY_EMAIL,
    "BT-84": N_("IBAN (Bank Account)"),
    "BT-86": N_("SWIFT number (Bank)"),
}
# The terms of a line read from one of its fields, by that field's label.
_LINE_TERMS = {
    "BT-129": ITEM_LABELS["qty"],
    "BT-130": N_("UOM"),
    "BT-131": ITEM_LABELS["amount"],
    "BT-146": ITEM_LABELS["rate"],
    "BT-153": ITEM_LABELS["item_name"],
    "BT-154": ITEM_LABELS["description"],
    "BT-155": ITEM_LABELS["item_code"],
}
# An address's terms of the seller, the buyer and the deliver-to address, by the Address's field.
_ADDRESS_TERMS = {
    "address_line1": ("BT-35", "BT-50", "BT-75"),
    "address_line2": ("BT-36", "BT-51", "BT-76"),
    "city": ("BT-37", "BT-52", "BT-77"),
    "pincode": ("BT-38", "BT-53", "BT-78"),
    "state": ("BT-39", "BT-54", "BT-79"),
    "country": ("BT-40", "BT-55", "BT-80"),
}


class Target(NamedTuple):
    """The field of a record a message leads to (REQ-002-PRS-F018): a field of a table of the
    invoice with the row, where the message names one."""

    doctype: str
    name: str
    field: str
    row: int | None = None


_SALES_INVOICE = "Sales Invoice"
# The invoice's fields that copy another record's, which ERPNext fetches from it, by the field of
# the invoice naming the record, its doctype and its field: a message on one leads there.
_COPIED = {
    "company_tax_id": ("company", "Company", "tax_id"),
    "tax_id": ("customer", "Customer", "tax_id"),
    "customer_name": ("customer", "Customer", "customer_name"),
}
# The fields of other records the invoice copies, which it takes again only when it is saved.
COPIED_FIELDS = frozenset((doctype, field) for _, doctype, field in _COPIED.values())
# The invoice's tables, whose field a message leads to with its row.
_TABLES = frozenset(table for table in TABLE_LABELS if table != "invoice")


def _field_targets(
    invoice: Mapping[str, object],
    customer: Mapping[str, object],
    bank: BankAccountRecord | None,
) -> dict[_Label, Target]:
    """The field each label of the mapping names, where the invoice names its record."""
    targets: dict[_Label, Target] = {}

    def add(label: _Label, doctype: str, name: object, field: str) -> None:
        if isinstance(name, str) and name.strip():
            targets[label] = Target(doctype, name, field)

    number = invoice.get("name")
    for field, label in LABELS.items():
        if field != "name":
            add(
                label,
                _SALES_INVOICE,
                number,
                "return_against" if field == "adjustment_against" else field,
            )
    for field, (link, doctype, source) in _COPIED.items():
        add(LABELS[field], doctype, invoice.get(link), source)
    for table in _TABLES:
        for label in TABLE_LABELS[table].values():
            add(label, _SALES_INVOICE, number, table)
    tables = (
        (ITEMS, "items"),
        (SALES_ORDER, "items"),
        (TAXES, "taxes"),
        (PAYMENT_SCHEDULE, "payment_schedule"),
        (PAYMENTS, "payments"),
        (ADVANCES, "advances"),
    )
    for label, table in tables:
        add(label, _SALES_INVOICE, number, table)
    for label in (*_LINE_TERMS.values(), ITEM_LABELS["item_tax_template"]):
        add((label, ITEM), _SALES_INVOICE, number, "items")
    # A line's unit, as the refusal of one without a code names it.
    add(_LINE_TERMS["BT-130"], _SALES_INVOICE, number, "items")
    add(PROFILE_LABEL, _SALES_INVOICE, number, PROFILE)
    add(OWN_REASON_LABEL, _SALES_INVOICE, number, OWN_REASON)
    company = invoice.get("company")
    for label, field in (
        (COMPANY, "company_name"),
        (COMPANY_EMAIL, "email"),
        (COMPANY_PHONE, "phone_no"),
        (TAX_NUMBER_LABEL, TAX_NUMBER),
        (REGISTER_NUMBER, "register_number"),
        (N_("Register Type (Company)"), "register_type"),
        (N_("Default Currency (Company)"), "default_currency"),
    ):
        add(label, "Company", company, field)
    name = invoice.get("customer")
    add(SUPPLIER_NUMBERS, "Customer", name, "supplier_numbers")
    add(CUSTOMER_EMAIL, "Customer", name, "email_id")
    person = invoice.get("contact_person")
    add(CONTACT_PERSON_EMAILS, "Contact", person, "email_ids")
    add(PERSON_NAME, "Contact", person, "first_name")
    for label in (PERSON_PHONE, PERSON_MOBILE, PERSON_NUMBERS):
        add(label, "Contact", person, "phone_nos")
    add(BILLING_EMAIL, "Address", invoice.get("customer_address"), "email_id")
    primary = customer.get("customer_primary_contact")
    add(PRIMARY_CONTACT_EMAILS, "Contact", primary, "email_ids")
    seller = invoice.get("company_contact_person")
    for label, field in (
        (N_("Full Name (Contact)"), "first_name"),
        (N_("Phone (Contact)"), "phone_nos"),
        (N_("Mobile No (Contact)"), "phone_nos"),
        (CONTACT_NUMBERS, "phone_nos"),
        (N_("Email Address (Contact)"), "email_ids"),
    ):
        add(label, "Contact", seller, field)
    settings = "Haflinger Saddle Settings"
    add(DEFAULT_MODE_OF_PAYMENT, settings, settings, "default_mode_of_payment")
    if bank is not None:
        add(N_("IBAN (Bank Account)"), "Bank Account", bank["account"].get("name"), "iban")
        add(N_("SWIFT number (Bank)"), "Bank", bank["account"].get("bank"), "swift_number")
    for field, label in ADDRESS_LABELS.items():
        for where in ("company_address", "customer_address", "shipping_address_name"):
            add((label, LABELS[where]), "Address", invoice.get(where), field)
    return targets


def term_targets(records: Records) -> dict[str, Target]:
    """The field each term is read from, as `term_labels` names it, where the invoice names its
    record (REQ-002-PRS-F018); a term read from one of several fields leads to none. As
    `term_labels`, it raises the refusal of an invoice whose lines `to_invoice` refuses."""
    targets = _field_targets(records["invoice"], records["customer"], records["bank_account"])
    labels, either = _term_sources(records)
    return {
        term: targets[label]
        for term, label in labels.items()
        if term not in either and label in targets
    }


def refusal_target(records: Records, error: MappingError) -> Target | None:
    """The field the mapping's refusal names, with its row where it is one of the invoice's
    tables; None where the refusal names no field the invoice's records hold
    (REQ-002-PRS-F018)."""
    return _target(
        _field_targets(records["invoice"], records["customer"], records["bank_account"]), error
    )


def invoice_refusal_target(invoice: Mapping[str, object], error: MappingError) -> Target | None:
    """As `refusal_target`, for a refusal before the records are read, as of a mode of payment
    or a code they look up: the field of the invoice or of its table it names."""
    return _target(_field_targets(invoice, {}, None), error)


def _target(targets: Mapping[_Label, Target], error: MappingError) -> Target | None:
    if error.field is None:
        return None
    target = targets.get(error.field)
    if target is not None and target.doctype == _SALES_INVOICE and target.field in _TABLES:
        return target._replace(row=error.row)
    return target


def term_labels(records: Records, translate: Callable[[str], str] = str) -> dict[str, str]:
    """The label of the field each term is read from, for the invoice `to_invoice` mapped, so
    that a finding Haflinger names the term for can name the field (REQ-001-PRS-F004): an
    address's field by the invoice's field that names the address, a line's without its row. A
    term worked out from several fields, such as a total of the lines, names none; one left empty
    because ERPNext proposes no record, as a bank account, names where ERPNext looks for one. In
    the language `translate` gives, as Frappe's `_` (REQ-001-PRS-NF004). For an invoice
    `to_invoice` maps: its lines are mapped again for their VAT groups, so one it refuses raises
    the refusal here too."""
    labels, either = _term_sources(records)
    translated = {term: _translated(label, translate) for term, label in labels.items()}
    for term, fields in either.items():
        named = [_translated(label, translate) for label in fields]
        translated[term] = named[0]
        for other in named[1:]:
            translated[term] = translate(N_("{0} or {1}")).format(translated[term], other)
    return translated


_Label = str | tuple[str, str]


def _term_sources(records: Records) -> tuple[dict[str, _Label], dict[str, list[_Label]]]:
    """The label of the field each term is read from, as `term_labels` gives it, untranslated;
    and, apart, the terms read from one of several fields, with the label of each."""
    invoice = records["invoice"]
    labels: dict[str, str | tuple[str, str]] = {
        term: LABELS[name] for term, name in _INVOICE_TERMS.items()
    }
    labels["BT-25"] = against_label(invoice)
    # BG-14 from the delivery notes names no field of the invoice.
    if invoicing_period(records) is not None and not (
        invoice.get("from_date") and invoice.get("to_date")
    ):
        labels.pop("BT-73")
        labels.pop("BT-74")
    labels.update(_RECORD_TERMS)
    # Without an account, where ERPNext looks for one, not the IBAN of one that isn't there;
    # BG-17 for XRechnung's rule, which names the group.
    if records["bank_account"] is None:
        labels["BT-84"] = labels["BG-17"] = _NO_BANK_ACCOUNT
    # Where the label is one of several fields, any of which gives the term.
    either: dict[str, list[str | tuple[str, str]]] = {}
    # Without a mode of payment, where `mode_of_payment` looks for one; BG-16 for XRechnung's
    # rule, which names the group (BR-DE-1).
    if records["means_code"] is None:
        either["BG-16"] = either["BT-81"] = _mode_sources(invoice)
    company = records["company"]
    if text_of(company, TAX_NUMBER, label=TAX_NUMBER_LABEL) is not None:
        labels["BT-32"] = TAX_NUMBER_LABEL
    if text_of(company, "register_number", label=REGISTER_NUMBER) is not None:
        labels["BT-30"] = REGISTER_NUMBER
    # Not for a seller identifier missing, as BR-CO-26's: that is the company's to give.
    if supplier_number(records):
        labels["BT-29"] = SUPPLIER_NUMBERS
    # Where a group states the invoice's own exemption text, as `vat_breakdown` decides it.
    # The lines are mapped again only for an invoice with a line whose category states an
    # exemption reason.
    exempt = any(codes["vat_category"] in EXEMPTION_CATEGORIES for codes in records["line_codes"])
    groups = list(vat_groups(mapped_lines(records)).values()) if exempt else []
    own_reason = own_exemption_reason(invoice) is not None
    if own_reason and any(takes_own_reason(group) for group in groups):
        labels["BT-120"] = OWN_REASON_LABEL
    # Each group that states no exemption reason where its category asks for one: where its
    # reason would come from, as `vat_breakdown` decides it.
    places = [
        place
        for group in groups
        if states_no_reason(group, own_reason=own_reason)
        for place in _reason_places(group, invoice)
    ]
    if places:
        either["BT-120"] = either["BT-121"] = list(dict.fromkeys(places))
    labels.update({term: (label, ITEM) for term, label in _LINE_TERMS.items()})
    # BG-6, as `_seller_contact` reads it.
    if text_of(invoice, "company_contact_person") is not None:
        labels.update(
            {
                "BT-41": N_("Full Name (Contact)"),
                "BT-42": contact_phone(records)[1],
                "BT-43": contact_email(records)[1],
            }
        )
    else:
        labels.update(
            {
                "BT-41": seller_point(records)[2],
                "BT-42": COMPANY_PHONE,
                "BT-43": COMPANY_EMAIL,
            }
        )
    labels["BT-49"] = buyer_email(records)[1]
    if (person := records["buyer_contact"]) is not None:
        labels["BT-56"] = PERSON_NAME
        labels["BT-57"] = person_phone(person)[1]
        labels["BT-58"] = CONTACT_PERSON_EMAILS
    # The deliver-to address, as `delivery_of` chooses it.
    delivery = deliver_to_field(records)
    # An address, and a field of it where the invoice names none: the invoice's field that names
    # one (REQ-002-PRS-F018).
    company_address, customer_address = LABELS["company_address"], LABELS["customer_address"]
    labels["BG-5"], labels["BG-8"] = company_address, customer_address
    named = {
        where: text_of(invoice, where) is not None and records[where] is not None
        for where in ("company_address", "customer_address")
    }
    for name, (seller, buyer, deliver_to) in _ADDRESS_TERMS.items():
        label = ADDRESS_LABELS[name]
        labels[seller] = (label, company_address) if named["company_address"] else company_address
        labels[buyer] = (label, customer_address) if named["customer_address"] else customer_address
        if delivery is not None:
            labels[deliver_to] = (label, LABELS[delivery])
    # A line's VAT rate, from its Item Tax Template beside the invoice's tax rows.
    labels["BT-152"] = ITEM_LABELS["item_tax_template"]
    return labels, either


def _translated(label: str | tuple[str, str], translate: Callable[[str], str]) -> str:
    """A field's label; one of a table or an address, by the field and where it is; without the
    white space some translations put around a label."""
    if isinstance(label, tuple):
        return translate(N_("{0} ({1})")).format(
            translate(label[0]).strip(), translate(label[1]).strip()
        )
    return translate(label).strip()


def _mode_sources(invoice: Mapping[str, object]) -> list[str | tuple[str, str]]:
    """Where `mode_of_payment` finds the invoice's mode of payment: its payments where it is a POS
    invoice, else its payment schedule, which ERPNext clears on a return and an opening invoice
    too (`validate_invoice_documents_schedule`); then the app's setting."""
    sources: list[str | tuple[str, str]] = []
    if invoice.get("is_pos"):
        sources.append(PAYMENT_LABELS["mode_of_payment"])
    elif not invoice.get("is_return") and invoice.get("is_opening") != "Yes":
        sources.append(SCHEDULE_LABELS["mode_of_payment"])
    sources.append(DEFAULT_MODE_OF_PAYMENT)
    return sources


def _reason_places(
    group: list[MappedLine], invoice: Mapping[str, object]
) -> list[str | tuple[str, str]]:
    """Where a VAT group's exemption reason would come from: the template each of its lines takes
    its category from, to which the reason is linked, and the invoice's own text where the group
    would take it (`takes_own_reason`)."""
    from_item = {line["codes"]["from_item_template"] for line in group}
    places: list[str | tuple[str, str]] = []
    if False in from_item:
        places.append(LABELS["taxes_and_charges"])
    if True in from_item:
        places.append((ITEM_LABELS["item_tax_template"], ITEM))
    if OWN_REASON in invoice and takes_own_reason(group):
        places.append(OWN_REASON_LABEL)
    return places
