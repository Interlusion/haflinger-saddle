"""The operator's steps on an intake: close, read again, create the draft or the supplier, record a
tax ID, the offers and the next step, and the form's HTML (REQ-003-PRS-F001, REQ-003-PRS-F002).
"""

import json
import re
from collections.abc import Callable
from datetime import date
from typing import Any
from urllib.parse import quote

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import escape_html, formatdate
from redis.exceptions import RedisError

from haflinger_saddle import codes, read_labels
from haflinger_saddle.intake.common import (
    DOCTYPE,
    PURCHASE_INVOICE,
    _refusal_text,
    _save,
    _seller,
    _text,
    last_invoice,
)
from haflinger_saddle.intake.draft import make_draft
from haflinger_saddle.intake.files import _UNNAMEABLE, _clear, _delete
from haflinger_saddle.intake.job import _ACTIVE, _known_number, _queue, being_read
from haflinger_saddle.intake.reasons import (
    _BEING_READ,
    DRAFT_DELETED,
    DRAFT_MADE,
    DRAFT_STOPPED,
    NOT_STARTED,
    READING_STOPPED,
    TIME_UP,
    _languages,
    _no_unit,
    _type_code_named,
    _unit_template,
    _written,
    waiting_reason,
)
from haflinger_saddle.intake.receiving import _being_taken, _email_to_take, _queue_take
from haflinger_saddle.mapping import purchase_invoice
from haflinger_saddle.mapping.addresses import read_address_fields
from haflinger_saddle.mapping.errors import MappingError
from haflinger_saddle.mapping.identifiers import compact, same

# An address's title, which its name holds with its type, and a number where the name is taken.
_ADDRESS_TITLE = 120


@frappe.whitelist(methods=["POST"])
def close(intake: str, reason: str | None = None) -> None:
    """The intake Closed by the operator, with the reason, also in its timeline, as when the
    invoice is rejected, unless `_close_refusal` says why not (REQ-003-PRS-F002); one holding an
    e-invoice it read is marked so, for good (REQ-003-PRS-NF001)."""
    doc = _changeable(intake, _close_refusal)
    if not (reason or "").strip():
        frappe.throw(
            _("Give the reason for closing the intake, such as why the invoice is rejected.")
        )
    # Cut before it is escaped, by `_text`, so that no escape is split.
    closed = _("closed by {0}: {1}").format(frappe.session.user, _text((reason or "").strip()))
    doc.status, doc.reason = "Closed", closed
    if doc.read_values:
        doc.closed_with_e_invoice = 1
    _save(doc)
    doc.add_comment("Comment", closed)


@frappe.whitelist(methods=["POST"])
def close_several(intakes: list[str] | str, reason: str | None = None) -> list[list[str]]:
    """The intakes closed by the operator from the list, with one reason; each that can't be
    closed, with why, also where the queue doesn't answer whether its e-mail is being taken, and
    the others closed (REQ-003-PRS-F002)."""
    names = frappe.parse_json(intakes) if isinstance(intakes, str) else intakes
    if not (reason or "").strip():
        frappe.throw(
            _("Give the reason for closing the intakes, such as why the invoices are rejected.")
        )
    refused: list[list[str]] = []
    for name in names:
        frappe.db.savepoint("haflinger_close")
        try:
            close(str(name), reason)
        except (frappe.ValidationError, frappe.PermissionError, RedisError) as error:
            frappe.db.rollback(save_point="haflinger_close")
            refused.append([str(name), _refusal_text(error)])
    return refused


def next_step(doc: Document, *, may_change: bool, may_create_supplier: bool) -> str | None:
    """What the operator does next with the intake, for its status and reason, without a step
    the user may not take (REQ-003-PRS-F001); none for a closed one, nor once its purchase
    invoice is submitted."""
    if doc.status == "Received":
        return _(
            "The intake waits for its reading, which takes a few minutes. Where every new intake "
            "stays Received, no worker for the long queue runs: tell the administrator."
        )
    # As while its draft is made at once: no step is taken meanwhile (REQ-003-PRS-F002).
    if being_read(doc.reading_started):
        return _(_BEING_READ)
    if doc.status == "Draft made":
        return _invoice_step(doc.purchase_invoice, may_change=may_change)
    if not may_change:
        return None
    if doc.status == "Failed" and (
        _written(doc.reason, READING_STOPPED) or _written(doc.reason, NOT_STARTED)
    ):
        return _(
            "The reading stopped or didn't start, as when the worker for the long queue doesn't "
            "run or lacks memory: tell the administrator, then click Read again."
        )
    if doc.status == "Failed":
        return _(
            "Where the cause is gone, click Read again; to reject the file, close the intake with "
            "the reason."
        )
    if doc.status == "Not an e-invoice":
        return _(
            "The files hold no e-invoice. Where they hold an invoice, enter the purchase invoice "
            "by hand from them, attach them to it, then close the intake; where they hold none, "
            "as an e-mail that is no invoice, close the intake."
        )
    if doc.status == "Duplicate":
        if frappe.db.get_value(DOCTYPE, doc.earlier, "status") in _ACTIVE:
            return _("The same e-invoice file came before as {0}: close this intake.").format(
                doc.earlier
            )
        return _(
            "{0}, which had the same e-invoice file, is closed or gone: click Read again to read "
            "this intake on its own, or close it."
        ).format(doc.earlier)
    if doc.status != "Waiting":
        return None
    if not doc.company and frappe.has_permission("Company", "write"):
        return _(
            "Choose the company, save, then click Create draft. So that the next e-invoice is "
            "recognized, enter the company's VAT ID as its Tax ID."
        )
    if not doc.company:
        return _(
            "Choose the company, save, then click Create draft. So that the next e-invoice is "
            "recognized, ask someone who may change companies, as an Accounts Manager, to enter "
            "the company's VAT ID as its Tax ID."
        )
    if not doc.supplier and may_create_supplier and _create_supplier_refusal(doc) is None:
        return _(
            "Choose the supplier, or click Create supplier where it is a new one; save, then "
            "click Create draft."
        )
    if not doc.supplier and may_create_supplier:
        return _(
            "Choose the supplier, save, then click Create draft; where it is a new one, create "
            "it under Supplier, as the e-invoice names no seller (BT-27)."
        )
    if not doc.supplier:
        return _(
            "Choose the supplier, save, then click Create draft; where it is a new one, ask "
            "someone who may create suppliers, as a Purchase Master Manager."
        )
    # The type code named at the operator's Create draft, which the differing files or the known
    # number went to already (REQ-003-PRS-F028).
    if _type_code_named(doc.draft_reason):
        return _draft_step(doc)
    if doc.differ:
        return _(
            "Compare the PDF and the XML file: where the XML file is the invoice, click Create "
            "draft, which takes it; else close the intake."
        )
    if doc.earlier:
        return _(
            "Check {0}: where this is another invoice with the same number, click Create draft; "
            "where it is the same invoice, close this intake."
        ).format(doc.earlier)
    return _draft_step(doc)


def _draft_step(doc: Document) -> str:
    """What the operator does about the reason the draft waits for, or makes the draft."""
    reason = doc.draft_reason
    if not reason:
        return _("Click Create draft.")
    # The reason is in the language it was written in, which may be another than the reader's.
    languages = _languages()
    if any(reason.startswith(_text(_unit_template(lang).split("{0}")[0])) for lang in languages):
        no_unit = any(_text(_no_unit(lang)) in reason for lang in languages)
        if any(not row.uom for row in doc.units) and no_unit:
            if frappe.has_permission("Common Code", "write"):
                return _(
                    "Pick the unit of measure for each code under Units, save, then click Create "
                    "draft. So that the next e-invoice takes a code no unit carries, link its unit "
                    "to it in the code list of units: open the code's Common Code and add the UOM "
                    "under Applies To."
                )
            return _(
                "Pick the unit of measure for each code under Units, save, then click Create "
                "draft. So that the next e-invoice takes a code no unit carries, ask a System "
                "Manager to link its unit to it in the code list of units."
            )
        if any(not row.uom for row in doc.units):
            return _(
                "Pick the unit of measure for each code under Units, save, then click Create draft."
            )
        return _("The units are picked: click Create draft.")
    if _written(reason, TIME_UP):
        return _("Click Create draft.")
    if _written(reason, DRAFT_DELETED):
        return _(
            "Click Create draft for a new draft; to reject the invoice, close the intake with the "
            "reason."
        )
    if _written(reason, DRAFT_STOPPED):
        return _(
            "Click Create draft to try again; where it fails again, tell the administrator, who "
            "finds why in the Error Log."
        )
    if _type_code_named(reason):
        return _(
            "Check the type code and, where the e-invoice names an invoice it corrects, whether "
            "that one is booked already; then click Create draft, which makes an invoice of it, or "
            "close the intake with the reason."
        )
    return _(
        "Resolve what the reason names, then click Create draft. Where the draft can't take the "
        "e-invoice, as a credit note with a negative net total, enter the purchase invoice by "
        "hand from it, then close the intake."
    )


def _invoice_step(name: str, *, may_change: bool) -> str | None:
    """What the operator does with the intake's purchase invoice, or the last amendment of it:
    review and submit a draft, which a user who may delete it deletes to reject the invoice;
    amend a cancelled one, or close the intake, which keeps it on record; nothing once it is
    submitted."""
    invoice, docstatus = last_invoice(name)
    if docstatus == 0:
        step = _("Review the purchase invoice draft {0} and submit it.").format(invoice)
        may_delete = frappe.has_permission(PURCHASE_INVOICE, "delete", doc=invoice)
        if invoice == name and may_change and may_delete:
            step += " " + _(
                "To reject the invoice, delete the draft, then close the intake with the reason."
            )
        elif invoice == name and may_change:
            step += " " + _(
                "To reject the invoice, ask someone who may delete purchase invoices, as an "
                "Accounts Manager, to delete the draft, then close the intake with the reason."
            )
        return step
    if docstatus == 2:
        step = _("The purchase invoice {0} is cancelled: amend it to book the invoice.")
        step = step.format(invoice)
        if may_change:
            step += " " + _(
                "To reject the invoice, close the intake with the reason; the cancelled invoice "
                "stays on record."
            )
        return step
    return None


@frappe.whitelist(methods=["POST"])
def read_again(intake: str) -> None:
    """The intake Received again, without what was read and found, and its reading queued, unless
    `_read_again_refusal` says why not (REQ-003-PRS-F002). An intake of an e-mail without files,
    as one whose take failed or never ran, takes the e-mail's attachments again
    (REQ-003-PRS-F004)."""
    doc = _changeable(intake, _read_again_refusal)
    email = _email_to_take(doc)
    held = _clear(doc)
    doc.status, doc.reason, doc.reading_started = "Received", None, None
    for row in doc.files:
        row.result, row.e_invoice = None, 0
    if email:
        doc.communication = None
    _save(doc)
    _delete(held)
    if email:
        _queue_take(email, doc.name)
    else:
        _queue(doc.name)


def _changeable(intake: str, refusal: Callable[[Document], str | None]) -> Document:
    """The intake, where the user may change it and `refusal` finds nothing against the step."""
    doc = frappe.get_doc(DOCTYPE, intake)
    doc.check_permission("write")
    if why := refusal(doc):
        frappe.throw(why)
    return doc


def offers(doc: Document, *, may_change: bool, may_create_supplier: bool) -> dict[str, bool]:
    """The steps the intake's form offers its user, each where the step's own refusal finds
    nothing against it, so that the form offers no step the server refuses (REQ-003-PRS-F001).
    Whether its e-mail is being taken is asked of the queue once; where the queue doesn't
    answer, the form offers the steps and leaves the check to the step."""
    taken = False
    if may_change:
        try:
            taken = _being_taken(doc)
        except Exception:  # noqa: BLE001 - the form opens without the queue; the step checks
            taken = False
    return {
        "close": may_change and _close_refusal(doc, taken=taken) is None,
        "read_again": may_change and _read_again_refusal(doc, taken=taken) is None,
        "create_draft": may_change and _create_draft_refusal(doc) is None,
        "create_supplier": may_change
        and may_create_supplier
        and _create_supplier_refusal(doc) is None,
    }


def _close_refusal(doc: Document, *, taken: bool | None = None) -> str | None:
    """Why the intake can't be closed: it is closed, has a draft, other than a cancelled purchase
    invoice, is being read, or its e-mail is being taken, which would give the e-mail an intake
    of its own again (REQ-003-PRS-F002)."""
    if doc.status == "Closed":
        return _("The intake is closed already.")
    if doc.status == "Draft made" and last_invoice(doc.purchase_invoice or "")[1] != 2:
        return _("The intake has a draft; it is closed with its purchase invoice.")
    if being_read(doc.reading_started):
        return _(_BEING_READ)
    if _being_taken(doc) if taken is None else taken:
        return _("The e-mail is being taken; wait until it is, then close the intake.")
    return None


def _read_again_refusal(doc: Document, *, taken: bool | None = None) -> str | None:
    """Why the intake isn't read again: it has a draft, is being read, keeps its purchase
    invoice, or its e-mail's attachments are being taken (REQ-003-PRS-F002)."""
    if doc.status == "Draft made":
        return _("The intake has a draft; it is closed with its purchase invoice.")
    if being_read(doc.reading_started):
        return _(_BEING_READ)
    if doc.purchase_invoice:
        invoice = last_invoice(doc.purchase_invoice)[0]
        return _("The intake keeps its purchase invoice {0}; it isn't read again.").format(invoice)
    if _being_taken(doc) if taken is None else taken:
        return _("The e-mail is being taken; wait until it is, then read the intake again.")
    return None


def _create_draft_refusal(doc: Document) -> str | None:
    """Why the operator can't make the intake's draft: it is being read, or doesn't wait with its
    company, supplier and what was read (REQ-003-PRS-F002, REQ-003-PRS-F015)."""
    if being_read(doc.reading_started):
        return _(_BEING_READ)
    if doc.status != "Waiting" or not doc.company or not doc.supplier or not doc.read_values:
        return _("A draft is made only of an intake waiting with its company and supplier.")
    return None


def _create_supplier_refusal(doc: Document) -> str | None:
    """Why the operator can't create the supplier from the intake: it doesn't wait for one, or its
    e-invoice names no seller (BT-27) (REQ-003-PRS-F012); nor while it is being read
    (REQ-003-PRS-F002)."""
    if being_read(doc.reading_started):
        return _(_BEING_READ)
    if doc.status != "Waiting" or doc.supplier or not _seller(doc).get("name"):
        return _("The intake isn't waiting for a supplier the e-invoice names.")
    return None


def validate(doc: Document) -> None:
    """The intake's own check as it is saved: the company and supplier are the operator's to
    choose only while it waits, and its reason then follows them (REQ-003-PRS-F010,
    REQ-003-PRS-F011), and the earlier record with its invoice number (REQ-003-PRS-F014)."""
    if doc.is_new():
        # Frappe gives a new record the user's default company, which reading would keep as
        # chosen; an intake's company is recognized or chosen.
        doc.company = doc.supplier = None
    before = doc.get_doc_before_save()
    if before is not None and not doc.flags.from_reading and before.status != "Waiting":
        for field in ("company", "supplier"):
            if doc.has_value_changed(field):
                frappe.throw(
                    _("The company and supplier can be chosen only while the intake waits.")
                )
    if doc.status == "Waiting":
        # Also for a supplier the operator chose (REQ-003-PRS-F014).
        doc.earlier_doctype, doc.earlier = _known_number(doc) or (None, None)
        doc.reason = waiting_reason(doc)


def _free_name(doctype: str, name: str) -> str | None:
    """A record name of its own for a new record named after `name`, as ERPNext gives a second
    customer of one name; None where `name` is free, and the record is named as it would be."""
    if not frappe.db.exists(doctype, name):
        return None
    number = 2
    while frappe.db.exists(doctype, f"{name} - {number}"):
        number += 1
    return f"{name} - {number}"


def offers_for_supplier(doc: Document) -> bool:
    """Whether the intake offers to add what its e-invoice states to its supplier, the tax ID
    or an account: while it waits or has its draft, not while it waits with its draft deleted,
    as to reject the invoice before closing the intake; once it has its draft, only while the
    draft, or the last amendment of it, isn't cancelled and names that supplier, as the operator
    may have moved it to another (REQ-003-PRS-F011, REQ-003-PRS-F019)."""
    if doc.status not in ("Waiting", DRAFT_MADE) or not doc.supplier:
        return False
    if doc.status == "Waiting" and _written(doc.draft_reason, DRAFT_DELETED):
        return False
    if doc.purchase_invoice:
        invoice, docstatus = last_invoice(doc.purchase_invoice)
        supplier = frappe.db.get_value(PURCHASE_INVOICE, invoice, "supplier")
        return docstatus in (0, 1) and supplier == doc.supplier
    return True


def tax_id_offer(doc: Document) -> str | None:
    """The tax ID to record for the intake's supplier where it has none and no other supplier
    holds it: the e-invoice's VAT identifier (BT-31), else its tax number (BT-32), while the
    intake offers it (REQ-003-PRS-F011)."""
    if not offers_for_supplier(doc):
        return None
    if frappe.db.get_value("Supplier", doc.supplier, "tax_id"):
        return None
    value = _tax_id(_seller(doc))
    if value is None or _held_elsewhere(doc.supplier, value):
        return None
    return value


def _held_elsewhere(supplier: str, tax_id: str) -> bool:
    """Whether another supplier that isn't disabled holds the tax ID, as recognition compares
    it: a second would leave both unrecognized by it (REQ-003-PRS-F011)."""
    held = {tax_id, purchase_invoice.as_data(tax_id)}
    others = frappe.get_all(
        "Supplier",
        filters={"disabled": 0, "name": ["!=", supplier], "tax_id": ["is", "set"]},
        pluck="tax_id",
    )
    return any(other in held or same(other, tax_id) for other in others)


def _tax_id(seller: dict[str, Any]) -> str | None:
    """The seller's VAT identifier (BT-31), without white space and in capital letters
    (REQ-001-PRS-F010), else its tax number (BT-32), as stated."""
    return compact(seller.get("vat_id")) or seller.get("tax_registration_id") or None


@frappe.whitelist(methods=["POST"])
def record_tax_id(intake: str) -> None:
    """The e-invoice's tax ID recorded for the intake's supplier, which has none
    (REQ-003-PRS-F011)."""
    doc = frappe.get_doc(DOCTYPE, intake)
    doc.check_permission("write")
    value = tax_id_offer(doc)
    if value is None and _tax_id(_seller(doc)) is None:
        frappe.throw(_("There is no tax ID to record for the intake's supplier."))
    if value is None:
        frappe.throw(
            _(
                "The tax ID is recorded only while the intake waits or has its draft for its "
                "supplier, and while no other supplier holds it."
            )
        )
    supplier = frappe.get_doc("Supplier", doc.supplier)
    supplier.tax_id = purchase_invoice.as_data(value)
    supplier.save()


@frappe.whitelist(methods=["POST"])
def create_supplier(intake: str) -> str:
    """A supplier created by the operator from the e-invoice, the intake's supplier from then
    on: its name (BT-27), as tax ID its VAT identifier (BT-31), else its tax number (BT-32), its
    address (BG-5) where it has the parts ERPNext requires, and no bank account; what the address
    lacks is said on the intake (REQ-003-PRS-F012)."""
    doc = _changeable(intake, _create_supplier_refusal)
    seller = _seller(doc)
    # Text from the e-invoice without tags (REQ-003-PRS-NF004).
    fields = {
        name: purchase_invoice.as_data(value) if isinstance(value, str) else value
        for name, value in read_address_fields(seller).items()
    }
    missing = [
        _("no street") if not fields["address_line1"] else None,
        _("no city") if not fields["city"] else None,
    ]
    country = None
    if code := seller.get("country_code"):
        try:
            country = codes.country_for(str(code))
        except MappingError:
            missing.append(_("no country for the code {0}").format(_text(code)))
    else:
        missing.append(_("no country"))
    name = purchase_invoice.as_data(seller["name"])
    tax_id = _tax_id(seller)
    supplier = frappe.get_doc(
        {
            "doctype": "Supplier",
            "supplier_name": name,
            "supplier_type": "Company",
            "tax_id": purchase_invoice.as_data(tax_id) if tax_id else None,
            "country": country,
        }
    )
    # Named after the supplier's name where ERPNext names suppliers so; Frappe takes no `<` or
    # `>` in a record's name.
    record = _UNNAMEABLE.sub("_", name)
    set_name = None
    if frappe.defaults.get_global_default("supp_master_name") == "Supplier Name":
        set_name = _free_name("Supplier", record) or (record if record != name else None)
    supplier.insert(set_name=set_name)
    if missing := [part for part in missing if part]:
        note = _("The supplier was created without an address: the e-invoice gives {0}.")
        lines = [doc.warnings, note.format(", ".join(missing))]
        doc.warnings = "\n".join(line for line in lines if line)
    else:
        frappe.get_doc(
            {
                "doctype": "Address",
                # Frappe names the address after its title and type, in 140 characters.
                "address_title": record[:_ADDRESS_TITLE],
                "address_type": "Billing",
                **fields,
                "country": country,
                "links": [{"link_doctype": "Supplier", "link_name": supplier.name}],
            }
        ).insert()
    doc.supplier = supplier.name
    _save(doc)
    return supplier.name


@frappe.whitelist(methods=["POST"])
def create_draft(intake: str) -> None:
    """The draft made by the operator, of an intake waiting with its company and supplier, also
    for a known invoice number, PDF and XML that differ, or another type code, which gives an
    invoice once the intake's reason names it; before, the intake waits naming it
    (REQ-003-PRS-F014, REQ-003-PRS-F015)."""
    doc = _changeable(intake, _create_draft_refusal)
    make_draft(doc, by_operator=True)
    _save(doc)


def draft_html(doc: Document) -> str:
    """The intake's purchase invoice draft, as a link; kept as text, so that it doesn't stop
    the draft's deletion (REQ-003-PRS-F001)."""
    if not doc.purchase_invoice:
        return ""
    href = f"/app/purchase-invoice/{quote(doc.purchase_invoice)}"
    label = escape_html(doc.purchase_invoice)
    return f'<p>{escape_html(_("Purchase invoice"))}: <a href="{escape_html(href)}">{label}</a></p>'


def earlier_html(doc: Document) -> str:
    """The earlier intake or purchase invoice the intake names, as a link (REQ-003-PRS-F013,
    REQ-003-PRS-F014); kept as text, so that it doesn't stop that record's deletion."""
    if not doc.earlier or not doc.earlier_doctype:
        return ""
    href = f"/app/{frappe.scrub(doc.earlier_doctype).replace('_', '-')}/{quote(doc.earlier)}"
    label = escape_html(f"{_(doc.earlier_doctype)} {doc.earlier}")
    return f'<p>{escape_html(_("Earlier"))}: <a href="{escape_html(href)}">{label}</a></p>'


def read_values_html(doc: Document) -> str:
    """What was read, as HTML whose every value is escaped: each group of terms a list of its
    terms by plain names, each repeated group numbered, each code of a code list the app brings
    with its name there, and each date as the site shows dates (REQ-003-PRS-F001)."""
    if not doc.read_values:
        return ""
    # Each code named once, however many lines show it.
    names: dict[tuple[str, str], str] = {}
    return _html(json.loads(doc.read_values), None, names)


# The plain names of the model's terms whose own name isn't one, by the model's name.
# Words written in capitals.
_CAPITALS = {"vat": "VAT", "id": "ID"}
# The code list of each term whose code is named, by the model's name.
_CODE_LISTS = {
    "means_code": codes.PAYMENT_MEANS,
    "category_code": codes.VAT_CATEGORIES,
    "vat_category_code": codes.VAT_CATEGORIES,
    "unit_code": codes.UNITS,
    "base_quantity_unit_code": codes.UNITS,
    "basis_period_unit": codes.UNITS,
    "exemption_reason_code": codes.EXEMPTION_REASONS,
}
# The terms holding a country code, named by ERPNext's countries.
_COUNTRIES = ("country_code", "item_country_of_origin")
_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
# The entries of a repeated group shown, of which a crafted e-invoice can hold hundreds of
# thousands (REQ-003-PRS-F001).
_LISTED = 500


def _html(value: object, key: str | None, names: dict[tuple[str, str], str]) -> str:
    if isinstance(value, dict):
        items = "".join(
            f"<dt>{escape_html(_label(name))}</dt><dd>{_html(item, name, names)}</dd>"
            for name, item in value.items()
        )
        return f"<dl>{items}</dl>"
    if isinstance(value, list):
        items = "".join(f"<li>{_html(item, key, names)}</li>" for item in value[:_LISTED])
        further = len(value) - _LISTED
        more = f"<p>{escape_html(_('{0} further').format(further))}</p>" if further > 0 else ""
        return f"<ol>{items}</ol>{more}"
    return escape_html(_shown_value(key, str(value), names))


def _label(name: str) -> str:
    if name in read_labels.LABELS:
        return _(read_labels.LABELS[name], context=read_labels.CONTEXT)
    words = [_CAPITALS.get(word, word) for word in name.split("_")]
    label = " ".join([words[0][:1].upper() + words[0][1:], *words[1:]])
    return _(label)


def _shown_value(key: str | None, value: str, names: dict[tuple[str, str], str]) -> str:
    """A code with its name, each looked up once in `names`; a date as the site shows dates, and
    as it came where it is none."""
    if key in _CODE_LISTS:
        uri = _CODE_LISTS[key]
        if (uri, value) not in names:
            names[uri, value] = codes.named(uri, value)
        return names[uri, value]
    if key in _COUNTRIES:
        if ("Country", value) not in names:
            country = codes.country_name(value)
            names["Country", value] = f"{value} ({_(country)})" if country else value
        return names["Country", value]
    if key and (key.endswith("date") or key in ("start", "end")) and _ISO_DATE.fullmatch(value):
        try:
            # A date object: Frappe takes the string of some dates, as 0001-01-01, for none.
            return formatdate(date.fromisoformat(value))
        except ValueError:
            return value
    return value
