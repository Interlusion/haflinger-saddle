"""The purchase invoice's hooks for a draft made from an intake: its box, notes and Skonto, the
findings checked, submit, part numbers, booking, deletion and amendments.
"""

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

import frappe
from frappe import _
from frappe.locale import get_number_format
from frappe.model.document import Document
from frappe.model.meta import get_field_precision
from frappe.utils import escape_html, fmt_money, formatdate, getdate, now_datetime

from haflinger_saddle import codes, kept, recognition, texts
from haflinger_saddle.intake.common import (
    _MARKUP,
    DOCTYPE,
    PURCHASE_INVOICE,
    _intake_of,
    _save,
    _text,
)
from haflinger_saddle.intake.draft import _counting, _total_differences
from haflinger_saddle.intake.files import _is_e_invoice, _keep_e_invoices, _own_file
from haflinger_saddle.intake.job import _counted, _findings_note
from haflinger_saddle.intake.reasons import DRAFT_DELETED, DRAFT_MADE, _wait_for_draft
from haflinger_saddle.mapping import purchase_invoice
from haflinger_saddle.mapping.decimals import from_stored
from haflinger_saddle.mapping.errors import MappingError


def draft_deleted(invoice: Document, method: str | None = None) -> None:
    """Frappe's `after_delete` of a Purchase Invoice, once it is gone, so that it isn't a known
    invoice number: its intake waits again, "draft deleted", unless it is closed
    (REQ-003-PRS-F002)."""
    for name in frappe.get_all(DOCTYPE, filters={"purchase_invoice": invoice.name}, pluck="name"):
        doc = frappe.get_doc(DOCTYPE, name)
        doc.purchase_invoice = doc.draft_warnings = None
        doc.booked = 0
        doc.flags.from_reading = True
        # One closed with its cancelled purchase invoice stays closed.
        if doc.status != "Closed":
            _wait_for_draft(doc, _(DRAFT_DELETED))
        _save(doc, ignore_permissions=True)


def mark_booked(invoice: Document, method: str | None = None) -> None:
    """Frappe's `on_submit` and `on_cancel` of a Purchase Invoice: its intake, also of the
    invoice it amends, is booked while it is submitted (REQ-003-PRS-F001), and one closed is
    Draft made again (REQ-003-PRS-F002)."""
    found = _intake_of(invoice)
    if found is None:
        return
    booked = int(invoice.docstatus == 1)
    frappe.db.set_value(DOCTYPE, found[0], "booked", booked, update_modified=False)
    if booked and frappe.db.get_value(DOCTYPE, found[0], "status") == "Closed":
        # Closed to reject its cancelled invoice, which is booked after all.
        doc = frappe.get_doc(DOCTYPE, found[0])
        doc.status, doc.reason = DRAFT_MADE, _text(doc.purchase_invoice)
        _save(doc, ignore_permissions=True)
        note = _("Draft made again: the purchase invoice {0} is submitted after all.")
        doc.add_comment("Info", note.format(_text(invoice.name)))


def draft_onload(invoice: Document, method: str | None = None) -> None:
    """Frappe's `onload` of a Purchase Invoice made from an intake, or amended from one: its
    intake, the e-invoice's findings and the warnings of an account the supplier doesn't hold
    and of what is paid already (REQ-003-PRS-F006, REQ-003-PRS-F019, REQ-003-PRS-F024); the
    Skonto, and the warning while the schedule doesn't hold it (REQ-003-PRS-F025); and, until
    it is submitted, each of its totals that differs from the e-invoice's, with both
    values (REQ-003-PRS-F021). The notes and the totals are lines of the form's box, a line
    about a field of the invoice leading to it (REQ-003-PRS-F026). A check that can't be made
    says so, and never keeps the form from opening or saving."""
    found = _intake_of(invoice)
    if found is None:
        return
    name, read_values = found
    invoice.set_onload("haflinger_intake", name)
    # A link only for who may open the intake (REQ-003-PRS-NF001).
    readable = frappe.has_permission(DOCTYPE, "read", name)
    invoice.set_onload("haflinger_intake_readable", readable)
    notes = read_notes(read_values, invoice.supplier, invoice)
    made = _made_notes(name, invoice.name) if invoice.docstatus == 0 else []
    lines = [_box_line(invoice, note) for note in _findings_note(name)]
    if invoice.docstatus == 0 and not invoice.get(CHECKED) and _counted(name)[1]:
        if _may_change(invoice):
            note = _("tick it on the {0} tab once the blocking findings are checked")
            note = note.format(_("E-Invoice"))
        else:
            # The step is for who may take it, whom the line names.
            note = _("not ticked yet: the blocking findings are to be checked before the submit")
        lines.append(_box_line(invoice, note, CHECKED))
    lines += [_box_line(invoice, note) for note in made + notes.warnings]
    lines += [_box_line(invoice, note, "payment_schedule") for note in notes.schedule]
    invoice.set_onload("haflinger_notes", lines)
    # Not to add from a cancelled one, nor while its intake is closed, as for a rejected
    # invoice, also from an amendment made since (REQ-003-PRS-F019).
    rejected = invoice.docstatus == 2 or frappe.db.get_value(DOCTYPE, name, "status") == "Closed"
    accounts = offered(notes.unknown_accounts) if not rejected else []
    invoice.set_onload("haflinger_unknown_accounts", accounts)
    invoice.set_onload(
        "haflinger_banks", {account: notes.banks.get(account) for account in accounts}
    )
    invoice.set_onload("haflinger_skonto", notes.skonto)
    if invoice.docstatus != 0:
        return
    try:
        differences = _total_differences(invoice, read_values)
    except Exception as error:  # noqa: BLE001 - the form opens and saves whatever the check meets
        note = _("The totals couldn't be checked: {0}").format(_reason(error))
        invoice.set_onload("haflinger_totals", [_box_line(invoice, note)])
        return
    lines = [_box_line(invoice, text, field) for field, text in differences]
    invoice.set_onload("haflinger_totals", lines)


def _may_change(invoice: Document) -> bool:
    return frappe.has_permission(PURCHASE_INVOICE, "write", invoice)


def _box_line(invoice: Document, message: str, field: str | None = None) -> dict[str, Any]:
    """A line of the purchase invoice's box: one about the invoice's `field` begins with its
    label and leads to it, and names who may change the invoice where the user may not
    (REQ-003-PRS-F026). As text, which the form escapes."""
    df = frappe.get_meta(PURCHASE_INVOICE).get_field(field) if field else None
    if df is None:
        # Also a field the site lacks, as one removed, rather than a form that doesn't open.
        return {"field": None, "message": message, "target": None, "hint": None}
    hint = None
    if not _may_change(invoice):
        hint = _(texts.MAY_NOT_CHANGE).format(
            _(PURCHASE_INVOICE), _(texts.WHO_MAY[PURCHASE_INVOICE])
        )
    return {
        "field": _(df.label),
        "message": message,
        "target": {"doctype": PURCHASE_INVOICE, "name": invoice.name, "field": field},
        "hint": hint,
    }


def _made_notes(intake: str, invoice: str) -> list[str]:
    """The intake's warnings, and the notes of its draft as it was made, as text, which the
    form escapes, for the draft alone, not an amendment, which the reviewer made after them
    (REQ-003-PRS-F015)."""
    stored = frappe.db.get_value(
        DOCTYPE, intake, ["purchase_invoice", "warnings", "draft_warnings"], as_dict=True
    )
    if not stored or stored.purchase_invoice != invoice:
        return []
    texts = (stored.warnings, stored.draft_warnings)
    lines = "\n".join(text for text in texts if text).splitlines()
    note = _("When the draft was made: {0}")
    return [note.format(_unmarked(line)) for line in lines if line.strip()]


def _unmarked(text: str) -> str:
    """Text the intake's fields hold, with `_MARKUP`'s escapes undone, and nothing else."""
    for character, escaped in _MARKUP.items():
        text = text.replace(str(escaped), chr(character))
    return text


def offered(accounts: list[str]) -> list[str]:
    """The accounts offered for adding to the supplier: none to a user who may not create bank
    accounts, who still sees the warning (REQ-003-PRS-F019)."""
    return accounts if frappe.has_permission("Bank Account", "create") else []


def _reason(error: Exception) -> str:
    return error.said(_) if isinstance(error, MappingError) else str(error)


@dataclass
class ReadNotes:
    """What a form shows of what the e-invoice states: warnings, the accounts to offer adding
    to the supplier, its Skonto, and a draft's warning of a Skonto its payment schedule doesn't
    hold."""

    warnings: list[str]
    unknown_accounts: list[str]
    skonto: list[str]
    banks: dict[str, str | None]
    schedule: list[str]


def read_notes(read_values: str, supplier: str | None, draft: Document | None = None) -> ReadNotes:
    """The warnings of an account the supplier doesn't hold and of what is paid already
    (REQ-003-PRS-F019, REQ-003-PRS-F024), the e-invoice's Skonto, and for `draft` the warning
    while its payment schedule doesn't hold it (REQ-003-PRS-F025); or a note that they couldn't
    be worked out, with the reason, so that a form never takes silence for no warning, and
    always opens. As text, which the forms escape."""
    try:
        read = json.loads(read_values)
        needed = (
            "type_code",
            "currency_code",
            "issue_date",
            "seller",
            "payee",
            "payment_instructions",
            "payment_terms",
            "payment_schedule",
            "totals",
        )
        model = purchase_invoice.invoice_of_read({key: read[key] for key in needed if key in read})
        warnings, unknown = payment_notes(model, supplier)
    except Exception as error:  # noqa: BLE001 - the form opens and saves whatever the check meets
        note = _("The e-invoice's warnings couldn't be worked out: {0}")
        return ReadNotes([note.format(_reason(error))], [], [], {}, [])
    # Apart, so that the banks, and the Skonto, leave the payment warnings as they are.
    try:
        bics = purchase_invoice.account_bics(model)
        banks = {account: _bank_of(bics.get(account)) for account in unknown}
    except Exception:  # noqa: BLE001 - the user then chooses the bank, as for one not found
        banks = {}
    try:
        skonto = _skonto_lines(model)
        schedule = _skonto_warning(model, draft) if draft is not None else []
    except Exception as error:  # noqa: BLE001 - the form opens and saves whatever the check meets
        note = _("The e-invoice's Skonto couldn't be worked out: {0}")
        return ReadNotes([*warnings, note.format(_reason(error))], unknown, [], banks, [])
    return ReadNotes(warnings, unknown, skonto, banks, schedule)


def _bank_of(bic: str | None) -> str | None:
    """The one bank whose BIC is `bic`, in 8 characters or in 11 ending in `XXX`
    (REQ-003-PRS-F019)."""
    if not bic:
        return None
    short = bic[:8] if len(bic) == 11 and bic.endswith("XXX") else bic
    written = sorted({short, f"{short}XXX"} if len(short) == 8 else {bic})
    banks = frappe.get_all("Bank", filters={"swift_number": ["in", written]}, pluck="name")
    return banks[0] if len(banks) == 1 else None


def _as_written(value: Decimal) -> str:
    """A number of the e-invoice's payment terms as it states it, with the system's decimal
    separator: neither rounded nor grouped, as its digits aren't bounded."""
    return f"{value:f}".replace(".", get_number_format().decimal_separator or ".")


def _skonto_lines(model: Any) -> list[str]:
    """Each discount for early payment the payment terms state: its percentage, base amount,
    days and last day (REQ-003-PRS-F025)."""
    lines: list[str] = []
    for skonto in purchase_invoice.skontos(model):
        percent, days = _as_written(skonto.percent), skonto.days
        base = None
        if skonto.base_amount is not None:
            base = f"{_as_written(skonto.base_amount)} {model.currency_code or ''}".rstrip()
        last_day = formatdate(skonto.last_day) if skonto.last_day is not None else None
        if base is None and last_day is None:
            line = _("{0} % Skonto within {1} days (BT-20)").format(percent, days)
        elif base is None:
            line = _("{0} % Skonto within {1} days, until {2} (BT-20)").format(
                percent, days, last_day
            )
        elif last_day is None:
            line = _("{0} % Skonto on {2} within {1} days (BT-20)").format(percent, days, base)
        else:
            line = _("{0} % Skonto on {2} within {1} days, until {3} (BT-20)").format(
                percent, days, base, last_day
            )
        lines.append(line)
    return lines


def _skonto_warning(model: Any, draft: Document) -> list[str]:
    """Until the draft is submitted, while it isn't marked as paid and has a payment schedule
    that holds no Skonto the e-invoice grants on the whole amount, the warning naming the
    percentage and last day of the one ending first that isn't past, and where no row is due by
    then, to move a row's due date there (REQ-003-PRS-F025). The app sets no discount itself."""
    skonto = purchase_invoice.skonto_for_schedule(model, today=_today())
    rows = draft.get("payment_schedule") or []
    if skonto is None or skonto.last_day is None or draft.docstatus != 0 or draft.is_paid:
        return []
    if not rows or any(_holds(row, skonto.percent, skonto.last_day) for row in rows):
        return []
    percent, last_day = _as_written(skonto.percent), formatdate(skonto.last_day)
    if not _may_change(draft):
        # The step is for who may take it, whom the draft's box names (REQ-003-PRS-F026).
        note = _("{0} % Skonto until {1} (BT-20): not entered in the payment schedule yet")
        return [note.format(percent, last_day)]
    if any(row.due_date and getdate(row.due_date) >= skonto.last_day for row in rows):
        note = _(
            "{0} % Skonto until {1} (BT-20): enter on a row the discount type Percentage, the "
            "discount {0} and the discount date {1}"
        )
    else:
        note = _(
            "{0} % Skonto until {1} (BT-20): move a row's due date there, then enter the "
            "discount type Percentage, the discount {0} and the discount date {1}"
        )
    return [note.format(percent, last_day)]


def _today() -> date:
    return getdate()


def _holds(row: Any, percent: Decimal, last_day: date) -> bool:
    """Whether a row of the payment schedule holds the Skonto."""
    df = row.meta.get_field("discount")
    stored = from_stored(
        row.discount or 0, get_field_precision(df, doc=row), term="BT-20", field=df.label
    )
    return (
        row.discount_type == "Percentage"
        and stored == percent
        and bool(row.discount_date)
        and getdate(row.discount_date) == last_day
    )


def payment_notes(model: Any, supplier: str | None) -> tuple[list[str], list[str]]:
    """The warnings of each account the e-invoice asks to be paid to that none of the supplier's
    bank accounts that aren't disabled holds, naming another payee (REQ-003-PRS-F019), and of
    what is paid or collected already (REQ-003-PRS-F024); and those accounts, for the forms to
    offer adding them to the supplier."""
    notes: list[str] = []
    unknown: list[str] = []
    if supplier:
        known = recognition.held_accounts(supplier).get(supplier, set())
        for account, payee in purchase_invoice.unknown_accounts(model, known):
            unknown.append(account)
            if payee:
                note = _(
                    "The e-invoice asks for payment to {0}, for {1}, an account the supplier "
                    "doesn't have"
                ).format(account, payee)
            else:
                note = _(
                    "The e-invoice asks for payment to {0}, an account the supplier doesn't have"
                ).format(account)
            notes.append(note)
    paid, means = purchase_invoice.paid_already(model)
    if paid is not None:
        note = _("{0} was paid already (BT-113): ERPNext shows the grand total as outstanding")
        notes.append(note.format(fmt_money(paid, currency=model.currency_code)))
    if means and purchase_invoice.is_cash(means):
        note = _(
            "Its payment means is {0} (BT-81): check whether it was paid already; don't pay it by "
            "transfer"
        )
        notes.append(note.format(codes.named(codes.PAYMENT_MEANS, means)))
    elif means:
        note = _(
            "The supplier collects it by its payment means {0} (BT-81); don't pay it by transfer"
        )
        notes.append(note.format(codes.named(codes.PAYMENT_MEANS, means)))
    return notes, unknown


# The reviewer's tick on a purchase invoice made from an intake, and who set it when
# (REQ-003-PRS-F022).
CHECKED = "haflinger_findings_checked"
CHECKED_BY = "haflinger_findings_checked_by"
CHECKED_ON = "haflinger_findings_checked_on"


def record_findings_checked(invoice: Document, method: str | None = None) -> None:
    """Frappe's `validate` of a Purchase Invoice: who ticked "Findings checked" and when, which
    the app alone records, kept while the tick stays (REQ-003-PRS-F022). A new invoice, an
    amendment too, starts without the tick it was copied with, as the form's Amend copies it."""
    if invoice.is_new() and invoice.get(CHECKED_ON):
        invoice.set(CHECKED, 0)
    if not invoice.get(CHECKED):
        invoice.set(CHECKED_BY, None)
        invoice.set(CHECKED_ON, None)
        return
    before = None if invoice.is_new() else invoice.get_doc_before_save()
    if before is not None and before.get(CHECKED) and before.get(CHECKED_ON):
        invoice.set(CHECKED_BY, before.get(CHECKED_BY))
        invoice.set(CHECKED_ON, before.get(CHECKED_ON))
    else:
        invoice.set(CHECKED_BY, frappe.session.user)
        invoice.set(CHECKED_ON, now_datetime())


def before_draft_submit(invoice: Document, method: str | None = None) -> None:
    """Frappe's `before_submit` of a Purchase Invoice made from an intake, or amended from one:
    refused while the e-invoice has a blocking finding and no one ticked "Findings checked"
    (REQ-003-PRS-F022), and while its kept e-invoice isn't attached as it was kept
    (REQ-003-PRS-F023), with every reason."""
    found = _intake_of(invoice)
    if found is None:
        return
    name = found[0]
    problems: list[str] = []
    blocking = _counted(name)[1]
    if blocking and not invoice.get(CHECKED):
        if blocking == 1:
            note = _(
                "The e-invoice has 1 blocking finding: check it on {1}, then tick {2} on the {3} "
                "tab"
            )
        else:
            note = _(
                "The e-invoice has {0} blocking findings: check them on {1}, then tick {2} on the "
                "{3} tab"
            )
        problems.append(note.format(blocking, name, _("Findings checked"), _("E-Invoice")))
    problems += kept.unchanged(invoice)
    if problems:
        frappe.throw("<br>".join(problems), title=_("Not submitted"))


def keep_for_amendment(invoice: Document, method: str | None = None) -> None:
    """Frappe's `on_update` of a Purchase Invoice: the amendment of one made from an intake
    keeps the intake's e-invoice anew (REQ-001-PRS-F005, REQ-003-PRS-F023), after
    `kept.drop_copies` dropped the copies Frappe made of the one amended."""
    if not (invoice.flags.in_insert and invoice.get("amended_from")) or invoice.get(kept.TABLE):
        return
    found = _intake_of(invoice)
    if found is None:
        return
    doc = frappe.get_doc(DOCTYPE, found[0])
    # Where the intake's e-invoice is gone, the amendment is made without, and its submit is
    # refused, saying so.
    for row in doc.files:
        if _is_e_invoice(row) and row.file:
            attached = {
                "name": row.file,
                "attached_to_doctype": DOCTYPE,
                "attached_to_name": doc.name,
            }
            if not frappe.db.exists("File", attached):
                return
            # Read as `_keep_e_invoices` reads it: its bytes may be gone from disk or unreadable,
            # or the file no longer one of the intake's own private files.
            try:
                _own_file(doc, row.file).get_content(encodings=())
            except OSError, frappe.ValidationError:
                frappe.clear_last_message()
                return
    _keep_e_invoices(doc, invoice)


def learn_part_numbers(invoice: Document, method: str | None = None) -> None:
    """Frappe's `on_submit` of a Purchase Invoice made from an intake: the supplier's part
    number each line with an item keeps, recorded on the item for the supplier, where it has
    none for it yet, no other item has that number for the supplier and the user may edit it,
    with a comment naming the invoice (REQ-003-PRS-F018). One that can't be recorded is logged,
    and the submit goes on."""
    if not invoice.supplier or _intake_of(invoice) is None:
        return
    items: set[str] = set()
    part_nos: set[str] = set()
    for line in invoice.items:
        part_no = line.get("haflinger_supplier_part_no")
        if not (line.item_code and part_no) or line.item_code in items or part_no in part_nos:
            continue
        items.add(line.item_code)
        part_nos.add(part_no)
        # Another item that counts with it for the supplier keeps it alone, so that it still
        # recognizes one (REQ-003-PRS-F017).
        # Received or escaped, whichever the line holds, as `_item` matches it, and exactly: the
        # database compares without regard to case (REQ-003-PRS-NF004).
        held = {part_no, part_no.replace("&lt;", "<"), purchase_invoice.no_tags(part_no)}
        rows = frappe.get_all(
            "Item Supplier",
            filters={
                "parenttype": "Item",
                "supplier": invoice.supplier,
                "supplier_part_no": ["in", sorted(held)],
            },
            fields=["parent", "supplier_part_no"],
        )
        holders = [row.parent for row in rows if row.supplier_part_no in held]
        if set(_counting(holders)) - {line.item_code}:
            continue
        item = frappe.get_doc("Item", line.item_code)
        rows = [row for row in item.supplier_items if row.supplier == invoice.supplier]
        if any(row.supplier_part_no for row in rows):
            continue
        if not frappe.has_permission("Item", "write", doc=item):
            continue
        frappe.db.savepoint("haflinger_part_no")
        shown = len(frappe.local.message_log)
        try:
            if rows:
                rows[0].supplier_part_no = part_no
            else:
                item.append(
                    "supplier_items", {"supplier": invoice.supplier, "supplier_part_no": part_no}
                )
            item.save()
            note = _("Supplier part number {0} of {1} recorded from {2}")
            item.add_comment(
                "Comment", escape_html(note.format(part_no, invoice.supplier, invoice.name))
            )
        except Exception:  # noqa: BLE001 - the submit goes on without the number
            # To the savepoint alone: a full rollback would undo the submit.
            frappe.db.rollback(save_point="haflinger_part_no")
            # The submit completes: the refusal's message isn't shown with it.
            del frappe.local.message_log[shown:]
            frappe.log_error(
                title=_("Supplier part number for {0} not recorded").format(line.item_code),
                reference_doctype=PURCHASE_INVOICE,
                reference_name=invoice.name,
            )


def amends_the_same(invoice: Document, method: str | None = None) -> None:
    """Frappe's `validate` of a Purchase Invoice: one made to amend another, as it is inserted
    or by a later change, only where its user may read that one; one amending an invoice that
    leads to an intake only in that invoice's company (REQ-003-PRS-F023); which invoice a saved
    one amends stays, where that leads to an intake, as its checks at submit find the intake
    through it (REQ-003-PRS-NF002)."""
    amended = invoice.get("amended_from")
    before = None if invoice.is_new() else invoice.get_doc_before_save()
    changed = before is None or before.get("amended_from") != amended
    if changed and before is not None and _intake_of(before) is not None:
        label = _(invoice.meta.get_label("amended_from"))
        frappe.throw(_("The app alone records the {0} of {1}").format(label, invoice.name))
    # Frappe refuses an invoice that doesn't exist as the link's value.
    if not amended or not frappe.db.exists(PURCHASE_INVOICE, amended):
        return
    note = _("This purchase invoice amends {0}, of another company or one you may not read")
    # Every amendment, so that the refusal doesn't tell which invoices came from an intake.
    if changed and not frappe.has_permission(PURCHASE_INVOICE, "read", doc=amended):
        frappe.throw(note.format(amended))
    company = frappe.db.get_value(PURCHASE_INVOICE, amended, "company")
    if company != invoice.company and _intake_of(invoice) is not None:
        frappe.throw(note.format(amended))
