"""The reasons an intake waits for, and the app's texts it stores and reads back, compared in each
of the app's languages (REQ-001-PRS-NF004).
"""

import re

from frappe import _
from frappe.gettext.translate import get_locales
from frappe.model.document import Document

from haflinger_saddle import texts
from haflinger_saddle.intake.common import _text
from haflinger_saddle.mapping import purchase_invoice
from haflinger_saddle.mapping.errors import MappingError
from haflinger_saddle.texts import N_

# The app's texts that an intake stores and the app reads back: written in the language of
# whoever writes them, and compared in each of the app's languages (`_written`,
# REQ-001-PRS-NF004).
# The reason an e-invoice read waits for where nothing is missing, until its draft is made.
NO_DRAFT_YET = N_("no draft made yet")
# The result of a file read as an e-invoice.
E_INVOICE = N_("E-invoice")
READING_STOPPED = N_("reading stopped")
# The reason of an intake whose reading the scheduler queued again, as none started, and of
# one whose reading then didn't start either (REQ-003-PRS-F002).
QUEUED_AGAIN = N_("queued again")
NOT_STARTED = N_("reading not started")
# The reasons an intake waits for whose draft the reading's time ended before, whose draft step
# ended in an error, and whose draft was deleted.
TIME_UP = N_("the reading's time was up before the draft was made")
DRAFT_STOPPED = N_("the draft couldn't be made; an administrator finds why in the Error Log")
DRAFT_DELETED = N_("draft deleted")
# Why a step waits for the intake's reading (REQ-003-PRS-F002).
_BEING_READ = N_("The intake is being read; wait until the reading ends.")
# The reason a PDF and an XML file of one e-invoice wait for where the PDF holds another XML.
DIFFER = N_("PDF and XML differ")


def _type_code_named(reason: str | None) -> bool:
    """Whether the draft's reason is its e-invoice's type code, which the operator's Create draft
    makes an invoice of (REQ-003-PRS-F028), in whichever of the app's languages it was written."""
    if not reason:
        return False
    for lang in _languages():
        start = _("the draft can't take: {0}", lang=lang).split("{0}")[0]
        for refusal in purchase_invoice.TYPE_CODE_REFUSALS:
            prefix = start + _(refusal, lang=lang).split("{0}")[0]
            if reason.startswith((prefix, _text(prefix))):
                return True
    return False


def _languages() -> list[str]:
    """The languages the app writes its texts in: English, and each it has a translation for."""
    return ["en", *get_locales("haflinger_saddle")]


def _written(stored: str | None, text: str) -> bool:
    """Whether a stored reason is the app's text, in English or in whichever of its languages it
    was written (REQ-001-PRS-NF004), stored as it is or escaped, as `_text` stores it. A reason
    is compared only where it was written moments before, or minutes, as the scheduler's: a
    translation changed since leaves an older one unrecognized."""
    if stored is None:
        return False
    said = {text, *(_(text, lang=lang) for lang in _languages())}
    return stored in said or stored in {_text(each) for each in said}


def waiting_reason(doc: Document) -> str:
    """What an e-invoice read waits for: what is still missing, or the earlier record with its
    invoice number, else its draft."""
    parts = [_(DIFFER)] if doc.differ else []
    if not doc.company:
        parts.append(doc.company_reason or _("company not recognized"))
    if not doc.supplier:
        parts.append(doc.supplier_reason or _("supplier not recognized"))
    if doc.earlier:
        known = _("a known invoice number: {0} {1}")
        parts.append(known.format(_(doc.earlier_doctype), _text(doc.earlier)))
    if doc.draft_reason:
        parts.append(doc.draft_reason)
    return "; ".join(parts) or _(NO_DRAFT_YET)


# The reading's own words, each with the pattern of what it says, its values in place of the
# placeholders.
_READING_SAID = tuple(
    (said, re.compile(re.escape(said).replace(re.escape("{0}"), "(.*)"), re.DOTALL))
    for said in texts.READING
)


def _reading_said(text: str) -> str:
    """A text of the reading's in the language of whoever stores it: its own words translated,
    Haflinger's reason as Haflinger wrote it (REQ-001-PRS-NF004)."""
    for said, pattern in _READING_SAID:
        if match := pattern.fullmatch(text):
            return _(said).format(*match.groups())
    return text


def _said(error: Exception) -> str:
    """What the reading's error says, as `_text`, in the language of whoever stores it."""
    return _text(_reading_said(str(error)))


DRAFT_MADE = "Draft made"
# More rates rounded than this are said in one line; more lines left out are named so far.
_ROUNDED_LISTED = 5


def _rounded(reports: tuple[MappingError, ...]) -> list[str]:
    if len(reports) <= _ROUNDED_LISTED:
        return [_described(report) for report in reports]
    note = _("{0} rates rounded (BT-131, Rate), the first in row {1}")
    return [note.format(len(reports), reports[0].row)]


def _described(error: MappingError) -> str:
    """The mapping's refusal or report in the user's language, with the business term, field and
    row it names (REQ-001-PRS-NF004)."""
    where = ", ".join(
        part
        for part in (
            error.term,
            _(error.field).strip() if error.field else None,
            _("Row {0}").format(error.row) if error.row else None,
        )
        if part
    )
    reason = error.said(_)
    return f"{reason} ({where})" if where else reason


def _wait_for_draft(doc: Document, reason: str) -> None:
    doc.draft_reason = _text(reason)
    doc.status = "Waiting"
    doc.reason = waiting_reason(doc)


def _no_unit(lang: str | None = None) -> str:
    return _("no unit carries it", lang=lang)


def _unit_template(lang: str | None = None) -> str:
    return _("a unit to pick for {0}", lang=lang)


def _unit_reason(named: str) -> str:
    """The reason an intake waits for units to pick, naming the codes and their units."""
    return _unit_template().format(named)
