"""The purchase invoice draft made from an e-invoice: its values, lines, units, taxes and notes,
and ERPNext's refusal (REQ-003-PRS-F015, REQ-003-PRS-F016).
"""

import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import frappe
from erpnext.controllers.accounts_controller import _get_taxes_and_charges
from erpnext.stock.get_item_details import get_item_tax_map
from frappe import _
from frappe.model.document import Document
from frappe.model.meta import get_field_precision
from frappe.utils import flt, fmt_money, formatdate

from haflinger_saddle import codes
from haflinger_saddle.intake.common import (
    _TEXT,
    ITEM_TAX,
    PURCHASE_INVOICE,
    PURCHASE_TAXES,
    _cut,
    _refusal_text,
    _roll_back,
    _shown,
    _text,
)
from haflinger_saddle.intake.files import _keep_e_invoices
from haflinger_saddle.intake.reasons import (
    _ROUNDED_LISTED,
    DRAFT_MADE,
    _described,
    _no_unit,
    _rounded,
    _type_code_named,
    _unit_reason,
    _wait_for_draft,
)
from haflinger_saddle.mapping import purchase_invoice
from haflinger_saddle.mapping.decimals import DEFAULT_ROUNDING, from_stored
from haflinger_saddle.mapping.errors import MappingError


def make_draft(
    doc: Document, *, by_operator: bool = False, kept_files: list[Document] | None = None
) -> None:
    """The purchase invoice draft of the intake, with its kept e-invoice files, each added to
    `kept_files`: Draft made; or Waiting, with what the draft can't take, a unit to pick, or
    ERPNext's message (REQ-003-PRS-F015, REQ-003-PRS-F016). The notes on the draft replace
    those of a draft made before, and go on the draft with the intake's warnings."""
    # The operator makes an invoice of a type code the draft doesn't take once the intake's
    # reason names it, not before: an intake that waited for more, or whose draft was deleted,
    # names it at the first Create draft. Where a later wait, as a unit to pick, replaced that
    # reason, or a release reworded it, the next Create draft names it again: one click more,
    # for a rare invoice, rather than a field that keeps the operator's word.
    any_type = by_operator and _type_code_named(doc.draft_reason)
    doc.draft_reason = doc.draft_warnings = None
    try:
        invoice = purchase_invoice.invoice_of_read(json.loads(doc.read_values))
        if invoice.currency_code:
            codes.currency_for(invoice.currency_code, term="BT-5", field="Currency")
        draft = purchase_invoice.to_draft(
            invoice, _precisions(invoice.currency_code), any_type=any_type
        )
    except MappingError as error:
        _wait_for_draft(doc, _("the draft can't take: {0}").format(_described(error)))
        return
    items = [_item(line, doc.supplier) for line in draft.lines]
    uoms = _units(doc, draft, items)
    if uoms is None:
        return
    taxes = _taxes(doc.company, draft)
    values = _draft_values(doc, draft, items, uoms, taxes)
    made = _insert_draft(doc, values)
    if made is None:
        return
    invoice_doc, notes = made
    notes += _taxes_erpnext_changed(invoice_doc, taxes, doc.read_values or "{}")
    notes = taxes.notes + notes + _amounts_otherwise(invoice_doc, draft)
    notes += _without_items(invoice_doc) + _unconverted(invoice_doc)
    notes += left_out_notes(draft.left_out)
    if draft.schedule_warning:
        notes.append(draft.schedule_warning.said(_))
    _keep_e_invoices(doc, invoice_doc, kept_files)
    # The mapping's own notes first, as that the e-invoice states no lines.
    notes = [note.said(_) for note in draft.notes] + _rounded(draft.reports) + notes
    # Each note escaped, as it may name what the e-invoice says.
    doc.draft_warnings = _cut("\n".join(_text(note) for note in notes), _TEXT) or None
    shown = [line for line in (doc.warnings, doc.draft_warnings) if line]
    if shown:
        # The intake's fields hold their text escaped already.
        invoice_doc.add_comment("Comment", "<br>".join(shown).replace("\n", "<br>"))
    doc.purchase_invoice = invoice_doc.name
    doc.status, doc.reason = DRAFT_MADE, _text(invoice_doc.name)


def _amounts_otherwise(invoice: Document, draft: purchase_invoice.Draft) -> list[str]:
    """A note per line whose amount ERPNext computed otherwise than the e-invoice's net amount
    (BT-131) the line's rate should give, as ERPNext's floating point arithmetic can round a half
    cent the other way, for the reviewer to check the rate (REQ-003-PRS-F027)."""
    notes = []
    for row, line in zip(invoice.items, draft.lines, strict=True):
        if line.net_amount is None:
            continue
        df = row.meta.get_field("amount")
        amount = from_stored(
            row.amount or 0, get_field_precision(df, doc=row), term="BT-131", field=df.label
        )
        if amount != line.net_amount:
            note = _(
                "line {0}: ERPNext computes its amount as {1}, the e-invoice states {2} (BT-131); "
                "check the rate"
            )
            notes.append(note.format(row.idx, amount, line.net_amount))
    return notes


def _without_items(invoice: Document) -> list[str]:
    """A note naming the lines without an item, and the account ERPNext books them to, for the
    reviewer to set an item or another account (REQ-003-PRS-F015)."""
    rows = [row for row in invoice.items if not row.item_code]
    if not rows:
        return []
    numbers = ", ".join(str(row.idx) for row in rows)
    accounts = ", ".join(sorted({row.expense_account or "-" for row in rows}))
    if len(rows) == 1:
        note = _("line {0} has no item: ERPNext books it to {1}; set an item or another account")
    else:
        note = _("lines {0} have no item: ERPNext books them to {1}; set items or other accounts")
    return [note.format(numbers, accounts)]


def left_out_notes(names: tuple[str, ...]) -> list[str]:
    """The note naming the lines of text left out of the draft, the first `_ROUNDED_LISTED` by
    their item names and the number of further ones (REQ-003-PRS-F015)."""
    if not names:
        return []
    named = "; ".join(names[:_ROUNDED_LISTED])
    if len(names) > _ROUNDED_LISTED:
        named += "; " + _("{0} further").format(len(names) - _ROUNDED_LISTED)
    return [_("left out of the draft, as their quantity and amount are 0: {0}").format(named)]


def _unconverted(invoice: Document) -> list[str]:
    """A note per line whose item has neither its unit as stock unit nor a conversion for it,
    which ERPNext then counts as one of the stock unit, for the reviewer to check its quantity
    (REQ-003-PRS-F027)."""
    notes = []
    units: dict[str, set[str]] = {}
    for row in invoice.items:
        if not row.item_code or row.uom == row.stock_uom or flt(row.conversion_factor) != 1:
            continue
        if row.item_code not in units:
            units[row.item_code] = _item_units(row.item_code)
        if row.uom in units[row.item_code]:
            continue
        note = _(
            "line {0}: its item {1} has no conversion from {2} to its stock unit {3}, so ERPNext "
            "counts 1 {2} as 1 {3}: check the quantity, or add the conversion to the item"
        )
        notes.append(note.format(row.idx, row.item_code, row.uom, row.stock_uom))
    return notes


def _taxes_erpnext_changed(invoice: Document, taxes: _Taxes, read_values: str) -> list[str]:
    """Where ERPNext set an item's own item tax template, or its rates, over the one the app
    chose, a note per line; where it added tax rows for the templates' accounts and the VAT then
    differs from the e-invoice's, a note naming its setting (REQ-003-PRS-F020)."""
    notes = []
    for number, (row, chosen) in enumerate(
        zip(invoice.items, taxes.line_templates, strict=True), start=1
    ):
        if not row.item_code:
            continue
        # As ERPNext works the rates out: the invoice's tax rows', then the template's.
        rates = get_item_tax_map(doc=invoice, tax_template=chosen, as_json=False)
        set_rates = json.loads(row.item_tax_rate or "{}")
        if row.item_tax_template != chosen or set_rates != rates:
            note = _(
                "line {0}: ERPNext set the item tax template or rates of its item ({1}) where the "
                "VAT category of the e-invoice gives {2}: check its VAT"
            )
            notes.append(note.format(number, row.item_tax_template or "-", chosen or "-"))
    added = any(row.get("set_by_item_tax_template") for row in invoice.taxes)
    if added and _total_differences(invoice, read_values, terms=_VAT_TERMS):
        note = _(
            "ERPNext added tax rows for the item tax templates' accounts ({0}, {1}): check the VAT"
        )
        setting = _("Automatically add Taxes and Charges from Item Tax Template")
        notes.append(note.format(setting, _("Accounts Settings")))
    return notes


def _precisions(currency: str | None) -> purchase_invoice.Precisions:
    """The precisions of the draft's number fields, its amounts' in the invoice's currency, and
    the site's rounding method."""
    item = frappe.get_meta("Purchase Invoice Item")
    header = frappe.get_meta(PURCHASE_INVOICE)
    return purchase_invoice.Precisions(
        rate=get_field_precision(item.get_field("rate"), currency=currency),
        quantity=get_field_precision(item.get_field("qty")),
        amount=get_field_precision(header.get_field("discount_amount"), currency=currency),
        line_amount=get_field_precision(item.get_field("amount"), currency=currency),
        # As ERPNext rounds the line's amount it computes (REQ-003-PRS-F027).
        rounding=frappe.get_system_settings("rounding_method") or DEFAULT_ROUNDING,
    )


def _item(line: purchase_invoice.DraftLine, supplier: str) -> str | None:
    """The line's item: by the seller's item identifier (BT-155) among the supplier's part
    numbers, else by the buyer's (BT-156) among the item codes, else by the standard identifier
    (BT-157) among the barcodes, each compared exactly and only where it finds one item that
    isn't disabled, is a purchase item and has no variants; the next step only where one finds
    none of those, and no item where it finds several (REQ-003-PRS-F017)."""
    steps = (
        ("Item Supplier", {"supplier": supplier}, "supplier_part_no", line.supplier_part_no),
        ("Item", {}, "name", line.buyer_item_id),
        ("Item Barcode", {}, "barcode", line.gtin),
    )
    for doctype, filters, field, value in steps:
        if not value:
            continue
        if doctype == "Item":
            # The database compares names without regard to case or trailing spaces.
            found = [value] if frappe.db.get_value("Item", value, "name") == value else []
        else:
            # A part number as the draft holds it, or as one learnt before held it
            # (REQ-003-PRS-NF004).
            values = {value, value.replace("&lt;", "<")}
            rows = frappe.get_all(
                doctype,
                filters={**filters, field: ["in", sorted(values)], "parenttype": "Item"},
                fields=[field, "parent"],
            )
            found = sorted({row.parent for row in rows if row.get(field) in values})
        if not found:
            continue
        # Only items that don't count: the step found none.
        if usable := _counting(found):
            return usable[0] if len(usable) == 1 else None
    return None


def _counting(items: list[str]) -> list[str]:
    """The items a line may be recognized as: not disabled, purchase items, without variants
    (REQ-003-PRS-F017)."""
    if not items:
        return []
    return frappe.get_all(
        "Item",
        filters={"name": ["in", items], "disabled": 0, "is_purchase_item": 1, "has_variants": 0},
        pluck="name",
    )


def _units(
    doc: Document, draft: purchase_invoice.Draft, items: list[str | None]
) -> list[str | None] | None:
    """Each line's unit of measure: the one unit that carries its code, else, of several, the
    one that is the line's item's stock unit or one of its conversion units, else the one the
    operator picked for the code; a charge's none, for ERPNext's Default Stock UOM. None where a
    code is left with none or several, for which the intake waits with a row to pick it in
    (REQ-003-PRS-F027)."""
    # The codes as the intake shows them, escaped and cut, as they come from the file.
    picked = {row.unit_code: row.uom for row in doc.units if row.uom}
    carrying: dict[str, list[str]] = {}
    own: dict[str, set[str]] = {}
    uoms: list[str | None] = []
    unresolved: dict[str, list[str]] = {}
    for line, item_code in zip(draft.lines, items, strict=True):
        code = line.unit_code
        if code is None:
            uoms.append(None)
            continue
        if code not in carrying:
            carrying[code] = codes.uoms_for(code)
        candidates = carrying[code]
        if len(candidates) > 1 and item_code:
            if item_code not in own:
                own[item_code] = _item_units(item_code)
            candidates = [uom for uom in candidates if uom in own[item_code]] or candidates
        if len(candidates) == 1:
            uoms.append(candidates[0])
        elif _shown(code) in picked:
            uoms.append(picked[_shown(code)])
        else:
            unresolved.setdefault(code, candidates)
            uoms.append(None)
    if not unresolved:
        return uoms
    rows = {row.unit_code: row for row in doc.units}
    for code in unresolved:
        name = _text(codes.code_name(codes.UNITS, code) or "") or None
        if _shown(code) not in rows:
            doc.append("units", {"unit_code": _shown(code), "unit_name": name})
        elif not rows[_shown(code)].unit_name:
            # A row from before the name was shown.
            rows[_shown(code)].unit_name = name
    named = "; ".join(
        f"{codes.named(codes.UNITS, code)}: {', '.join(candidates) if candidates else _no_unit()}"
        for code, candidates in unresolved.items()
    )
    _wait_for_draft(doc, _unit_reason(named))
    return None


def _item_units(item_code: str) -> set[str]:
    stock_uom = frappe.db.get_value("Item", item_code, "stock_uom")
    conversions = frappe.get_all(
        "UOM Conversion Detail", filters={"parenttype": "Item", "parent": item_code}, pluck="uom"
    )
    return {stock_uom, *conversions}


@dataclass(frozen=True)
class _Taxes:
    """The draft's purchase taxes template, each line's item tax template, and why one is
    missing."""

    template: str | None
    line_templates: list[str | None]
    notes: list[str]


# The categories whose VAT the buyer owes at a rate the e-invoice doesn't state, as 0 %.
_BUYER_OWES = ("AE", "K")


def _taxes(company: str, draft: purchase_invoice.Draft) -> _Taxes:
    """The company's purchase taxes template linked to the VAT category of the main VAT group,
    of several, within `S`, the one holding its rate; each line's item tax template, where its
    category differs from that group or, within `S`, that template doesn't hold its rate,
    linked to its category and, within `S`, holding its rate. Where none fits, or several, none,
    with a note naming the category and rate; a line in `AE` or `K` under a template holding no
    rate but 0 gets none, with a note that the reviewer chooses it; lines in `AE` or `K` beside
    others, a note that the reviewer checks each line's (REQ-003-PRS-F020)."""
    notes: list[str] = []
    found: dict[tuple[str, str, Decimal | None], str | None] = {}

    named: dict[str, str] = {}

    def template(doctype: str, category: str, rate: Decimal | None) -> str | None:
        key = (doctype, category, rate)
        if key not in found:
            found[key] = _template(doctype, company, category, rate, notes)
        return found[key]

    def shown(category: str) -> str:
        """The category with its name, looked up once for all lines."""
        if category not in named:
            named[category] = _category(category)
        return named[category]

    main = draft.vat_category
    purchase = template(PURCHASE_TAXES, main, draft.vat_rate) if main else None
    held = _rates(PURCHASE_TAXES, purchase) if purchase else set()
    line_templates: list[str | None] = []
    for line in draft.lines:
        category, rate = line.vat_category, line.vat_rate
        if not category or (category == main and (category != "S" or rate in held)):
            if category in _BUYER_OWES and purchase and not held - {Decimal(0)}:
                note = _(
                    "{0} lines at {1} %: the reviewer chooses the item tax template for the VAT "
                    "the buyer owes"
                )
                notes.append(note.format(shown(category), "-" if rate is None else rate))
            line_templates.append(None)
            continue
        line_templates.append(template(ITEM_TAX, category, rate))
    # One purchase template books either the VAT the buyer owes or the other: lines of both
    # leave the reviewer to check each line's item tax template.
    categories = {line.vat_category for line in draft.lines if line.vat_category}
    owed = sorted(categories & set(_BUYER_OWES))
    if owed and categories - set(_BUYER_OWES):
        mixed = _(
            "The e-invoice mixes VAT the buyer owes, in {0}, with other VAT: check each line's "
            "item tax template"
        )
        notes.append(mixed.format(", ".join(shown(category) for category in owed)))
    return _Taxes(purchase, line_templates, list(dict.fromkeys(notes)))


def _category(code: str) -> str:
    """A VAT category with its name, for the notes (REQ-003-PRS-F020)."""
    return codes.named(codes.VAT_CATEGORIES, code)


def _rates(doctype: str, name: str) -> set[Decimal]:
    """The rates the template's rows hold, as ERPNext keeps them (REQ-001-PRS-NF001)."""
    child, field = (
        ("Purchase Taxes and Charges", "rate")
        if doctype == PURCHASE_TAXES
        else ("Item Tax Template Detail", "tax_rate")
    )
    precision = get_field_precision(frappe.get_meta(child).get_field(field))
    rows = frappe.get_all(child, filters={"parenttype": doctype, "parent": name}, pluck=field)
    return {
        rate
        for value in rows
        if (rate := from_stored(value, precision, term="BT-119", field=field)) is not None
    }


def _template(
    doctype: str, company: str, category: str, rate: Decimal | None, notes: list[str]
) -> str | None:
    """The company's one enabled template of the doctype linked to the category; within `S`,
    an item tax template, or one of several purchase templates, holding the rate. Of several
    purchase templates, the company's default among those holding the rate, or, where none
    holds it, among those that hold no rate other than 0. Else None, with a note."""
    linked = codes.templates_for(doctype, category)
    filters = {"name": ["in", linked], "company": company, "disabled": 0}
    default: set[str] = set()
    if doctype == PURCHASE_TAXES and linked:
        default = set(frappe.get_all(doctype, filters={**filters, "is_default": 1}, pluck="name"))
    names = frappe.get_all(doctype, filters=filters, pluck="name") if linked else []
    holding = names
    if category == "S" and (doctype == ITEM_TAX or len(names) > 1):
        holding = [name for name in names if rate in _rates(doctype, name)]
    if len(holding) == 1:
        return holding[0]
    # Where none holds the rate, as in ERPNext's German setup, only one at 0 %, as its rates are
    # the item tax templates'.
    zero = {Decimal(0)}
    candidates = holding or [name for name in names if not _rates(doctype, name) - zero]
    defaults = [name for name in candidates if name in default]
    if len(defaults) == 1:
        return defaults[0]
    shown_rate = "-" if rate is None else rate
    if not names:
        note = _("{0}: none is linked to the VAT category {1} at {2} %, so the field is empty")
        notes.append(note.format(_(doctype), _category(category), shown_rate))
    elif not holding:
        note = _("{0}: {1} are linked to the VAT category {2}, none holds {3} %")
        notes.append(note.format(_(doctype), ", ".join(names), _category(category), shown_rate))
    else:
        note = _("{0}: {1} fit the VAT category {2} at {3} %, so the field is empty")
        notes.append(note.format(_(doctype), ", ".join(holding), _category(category), shown_rate))
    return None


def _draft_values(
    doc: Document,
    draft: purchase_invoice.Draft,
    items: list[str | None],
    uoms: list[str | None],
    taxes: _Taxes,
) -> dict[str, Any]:
    account = frappe.get_cached_value("Company", doc.company, "default_expense_account")
    stock_uom = frappe.db.get_single_value("Stock Settings", "stock_uom")
    # The template's rows, which the item tax rates are worked out with.
    tax_rows = _get_taxes_and_charges(PURCHASE_TAXES, taxes.template) if taxes.template else []
    lines = []
    for line, item_code, uom, item_tax in zip(
        draft.lines, items, uoms, taxes.line_templates, strict=True
    ):
        values = {
            "item_code": item_code,
            # The app's own name for a line, in the user's language.
            "item_name": purchase_invoice.as_data(line.named.said(_))
            if line.named
            else line.item_name,
            "description": purchase_invoice.as_html(line.named.said(_))
            if line.named
            else line.description,
            "haflinger_supplier_part_no": line.supplier_part_no,
            "haflinger_delivery_note": line.delivery_note,
            "haflinger_delivery_note_date": line.delivery_note_date,
            "qty": float(line.qty),
            "uom": uom or stock_uom,
            "rate": float(line.rate),
            # A recognized item's price list doesn't replace the e-invoice's rate.
            "price_list_rate": float(line.rate),
            "item_tax_template": item_tax,
        }
        if item_tax:
            values["item_tax_rate"] = get_item_tax_map(
                doc={"company": doc.company, "taxes": tax_rows}, tax_template=item_tax
            )
        if not item_code:
            # A line without an item takes the company's Default Cost of Goods Sold Account, and
            # its unit as its stock unit, so that ERPNext takes a part of it (REQ-003-PRS-F015).
            values["expense_account"] = account
            values["stock_uom"], values["conversion_factor"] = values["uom"], 1
        lines.append(values)
    values: dict[str, Any] = {
        "doctype": PURCHASE_INVOICE,
        "company": doc.company,
        "supplier": doc.supplier,
        "bill_no": draft.bill_no,
        "bill_date": draft.bill_date,
        "due_date": draft.due_date,
        "currency": draft.currency,
        "is_return": int(draft.is_return),
        "remarks": _remarks(draft),
        "taxes_and_charges": taxes.template,
        # The template's rows, as the form fetches them; ERPNext adds the item tax templates'
        # accounts where the site's setting says so (`_try_insert`).
        "taxes": tax_rows,
        # Pricing rules don't change the e-invoice's rates (REQ-003-PRS-F017).
        "ignore_pricing_rule": 1,
        "items": lines,
    }
    if draft.discount_amount is not None:
        values["apply_discount_on"] = "Net Total"
        values["discount_amount"] = float(draft.discount_amount)
    if draft.schedule:
        # Each term's amount as stated, without a discount (REQ-003-PRS-F025); ERPNext then sets
        # the latest row's due date as the invoice's.
        values["payment_schedule"] = [
            {
                "due_date": row.due_date,
                "payment_amount": float(row.amount),
                "description": row.description,
            }
            for row in draft.schedule
        ]
    return values


def _remarks(draft: purchase_invoice.Draft) -> str | None:
    """The draft's remarks, after ERPNext's own, which it writes only into empty remarks and its
    ledger entries take (REQ-003-PRS-F015); none where the draft has none, for ERPNext to
    write."""
    remarks = "\n".join(remark.said(_) for remark in draft.remarks) or None
    if not remarks or not draft.bill_no:
        return remarks
    against = _("Against Supplier Invoice {0}").format(draft.bill_no)
    if draft.bill_date:
        against += " " + _("dated {0}").format(formatdate(draft.bill_date))
    return f"{against}\n{remarks}"


def _insert_draft(doc: Document, values: dict[str, Any]) -> tuple[Document, list[str]] | None:
    """The draft inserted, with notes; where ERPNext refuses the payment schedule of the payment
    terms, or the e-invoice's due date (BT-9), it is inserted with ERPNext's own, and a note says
    so; where ERPNext refuses the draft, the intake waits with its message, and none remains
    (REQ-003-PRS-F015, REQ-003-PRS-F016)."""
    if values.get("payment_schedule"):
        try:
            made = _try_insert(values)
        except _Refused as refused:
            reason = refused.message
        else:
            # ERPNext takes rows up to 0.10 off its total; those the app keeps add up exactly.
            places = made.precision("grand_total")
            total = flt(made.rounded_total or made.grand_total, places)
            added = flt(sum(row.payment_amount for row in made.payment_schedule), places)
            if added == total:
                return made, []
            reason = _("they add up to {0}, the draft to {1}").format(added, total)
            # The insert undone, as `_try_insert` does where ERPNext refuses.
            frappe.db.rollback(save_point="haflinger_intake_draft")
        made_again = _insert_draft(doc, {**values, "payment_schedule": []})
        note = _(
            "ERPNext doesn't take the payment terms (BT-9, BT-X-275) as the payment schedule: "
            "{0}; the draft has its own"
        )
        if made_again is None:
            return None
        return made_again[0], [note.format(reason), *made_again[1]]
    due_date = values["due_date"]
    try:
        made = _try_insert(values)
    except _Refused as refused:
        if due_date is None:
            _wait_for_draft(doc, _("ERPNext refuses the draft: {0}").format(refused.message))
            return None
        try:
            made = _try_insert({**values, "due_date": None})
        except _Refused as again:
            _wait_for_draft(doc, _("ERPNext refuses the draft: {0}").format(again.message))
            return None
        note = _("ERPNext doesn't take the due date {0} (BT-9): {1}; the draft has its {2}")
        return made, [note.format(due_date, refused.message, made.due_date)]
    if due_date is not None and str(made.due_date) != str(due_date):
        note = _("ERPNext set the due date {0} for the due date {1} (BT-9)")
        return made, [note.format(made.due_date, due_date)]
    return made, []


class _Refused(Exception):  # noqa: N818 - ERPNext's verdict on the draft
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def _try_insert(values: dict[str, Any]) -> Document:
    """The purchase invoice inserted with the user's permissions; `_Refused`, with ERPNext's
    message as text, where it refuses, rolled back."""
    frappe.db.savepoint("haflinger_intake_draft")
    try:
        draft = frappe.get_doc(values)
        # As the form does, where Accounts Settings say so (REQ-003-PRS-F020).
        draft.append_taxes_from_item_tax_template()
        return draft.insert()
    except (frappe.ValidationError, frappe.PermissionError) as error:
        # ERPNext's refusal; anything else, as a database error, isn't one, and goes on.
        _roll_back("haflinger_intake_draft")
        message = _refusal_text(error)
        if isinstance(error, frappe.PermissionError):
            # The user it was made for: who queued the reading of a draft made at once, as the
            # uploader, or who clicked Create draft (REQ-003-PRS-F016).
            message = _("{0}, with the permissions of {1}").format(
                message.rstrip("."), frappe.session.user
            )
        raise _Refused(message) from None


# The totals whose difference is one of VAT (REQ-003-PRS-F020).
_VAT_TERMS = ("BT-110", "BT-111", "BT-112")


def _total_differences(
    invoice: Document, read_values: str, *, terms: tuple[str, ...] | None = None
) -> list[tuple[str, str]]:
    """Each total of the draft that differs from the e-invoice's, as its field and the text of
    both values, of the `terms` where given (REQ-003-PRS-F021)."""
    read = json.loads(read_values)
    # Only what the check needs, rather than the whole e-invoice, on each load and save.
    needed = {key: read[key] for key in ("type_code", "tax_currency_code", "totals") if key in read}
    model = purchase_invoice.invoice_of_read(needed)
    company_currency = frappe.get_cached_value("Company", invoice.company, "default_currency")
    meta = frappe.get_meta(PURCHASE_INVOICE)
    differences = []
    for total in purchase_invoice.checked_totals(model, company_currency):
        if terms is not None and total.term not in terms:
            continue
        df = meta.get_field(total.field)
        computed = from_stored(
            invoice.get(total.field) or 0,
            get_field_precision(df, doc=invoice),
            term=total.term,
            field=df.label,
        )
        if computed != total.stated:
            currency = company_currency if total.field.startswith("base_") else invoice.currency
            text = _("ERPNext {0}, the e-invoice ({1}) {2}").format(
                fmt_money(computed, currency=currency),
                total.term,
                fmt_money(total.as_written, currency=currency),
            )
            differences.append((total.field, text))
    return differences
