"""The lines of a sales invoice (REQ-002-PRS-F021)."""

import json
import re
from collections.abc import Mapping
from decimal import Decimal
from html.parser import HTMLParser
from typing import TypedDict, cast

from haflinger import InvoiceLine

from haflinger_saddle.mapping.errors import MappingError, Text
from haflinger_saddle.mapping.sales_invoice.labels import ITEM_LABELS, ITEMS, TAX_LABELS, TAXES
from haflinger_saddle.mapping.sales_invoice.records import (
    LineCodes,
    Records,
    amount_precisions,
    decimal_of,
    number_of,
    rows_of,
    signed,
    text_of,
    ticked,
)
from haflinger_saddle.texts import N_

# Not subject to VAT: an invoice of such lines alone, stated without VAT identifiers
# (REQ-002-PRS-F017).
_NOT_SUBJECT_TO_VAT = "O"
# What ERPNext's item tax rates hold for a tax account that doesn't apply to the line.
_NOT_APPLICABLE = "N/A"


def not_subject_to_vat(records: Records) -> bool:
    """Whether the invoice's lines are not subject to VAT, which they are all or none of
    (REQ-002-PRS-F017)."""
    line_codes = records["line_codes"]
    return bool(line_codes) and all(
        codes["vat_category"] == _NOT_SUBJECT_TO_VAT for codes in line_codes
    )


class _PlainText(HTMLParser):
    """A Text Editor's HTML as text, as a browser shows it: tags removed, entities decoded, white
    space collapsed, paragraphs and line breaks kept as line breaks, table cells apart, and what
    a browser doesn't show left out."""

    _BREAKS = frozenset(
        {"br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "table"}
    )
    _CELLS = frozenset({"td", "th"})
    _HIDDEN = frozenset({"head", "script", "style", "template"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._HIDDEN:
            self.hidden += 1
        elif tag in self._BREAKS:
            self.parts.append("\n")
        elif tag in self._CELLS:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._HIDDEN:
            self.hidden = max(self.hidden - 1, 0)
        elif tag in self._BREAKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            # A line break in the source is white space, as any other.
            self.parts.append(re.sub(r"\s+", " ", data))


# Text holds markup where one of the tags ERPNext's Text Editor writes, or a comment, starts
# in it; a `<` before anything else, as in `x<y`, is text.
_MARKUP = re.compile(
    r"<(?:/?(?:p|div|br|span|b|strong|i|em|u|s|a|ul|ol|li|table|tr|td|th|h[1-6]|blockquote"
    r"|pre|code|img|sub|sup|font|style|script|head|template)\b|!--)",
    re.IGNORECASE,
)


def _plain_text(description: str | None) -> str | None:
    """BT-154: a description holding markup as the text a browser shows, one line per paragraph
    or line break; one without, as stored."""
    if description is None or not _MARKUP.search(description):
        return description
    parser = _PlainText()
    parser.feed(description)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).split("\n"))
    return "\n".join(line for line in lines if line) or None


class MappedLine(TypedDict):
    line: InvoiceLine
    amount: Decimal  # BT-131, the line's amount before the additional discount
    net_amount: Decimal  # after it
    codes: LineCodes
    row: int


def _item_tax_rates(item: Mapping[str, object], precision: int, row: int) -> dict[str, Decimal]:
    """The rates of the line's item tax template, by tax account, as ERPNext holds them; a tax
    account that doesn't apply to the line, which ERPNext marks `N/A`, at zero, as ERPNext
    charges no tax of that account on it."""
    label = ITEM_LABELS["item_tax_rate"]
    text = text_of(item, "item_tax_rate", term="BT-152", label=label, row=row)
    try:
        rates: object = json.loads(text) if text is not None else {}
    except ValueError:
        rates = None
    if not isinstance(rates, dict):
        raise MappingError(
            N_("{0} holds no rates ({1})"),
            Text(label),
            repr(text),
            term="BT-152",
            field=label,
            row=row,
        )
    return {
        str(account): (
            Decimal(0).scaleb(-precision)
            if rate == _NOT_APPLICABLE
            else decimal_of(rate, precision, term="BT-152", label=label, row=row)
        )
        for account, rate in cast("dict[object, object]", rates).items()
    }


def _line_rate(
    item: Mapping[str, object], taxes: list[Mapping[str, object]], records: Records, row: int
) -> Decimal:
    """BT-152: the sum of the rates of the invoice's tax rows as they apply to the line, those of
    its item tax template in place of the rows' own."""
    precisions = records["precisions"]
    overrides = _item_tax_rates(item, precisions["taxes"]["rate"], row)
    rate = Decimal(0)
    for number, tax in enumerate(taxes, 1):
        account = text_of(
            tax, "account_head", term="BT-152", label=TAX_LABELS["account_head"], row=number
        )
        if account is not None and account in overrides:
            rate += overrides[account]
        else:
            rate += number_of(tax, "rate", precisions, "taxes", term="BT-152", row=number)
    return rate


def _lines(records: Records, is_return: bool) -> list[MappedLine]:
    """BG-25, with what the VAT breakdown and the allowances need of each line."""
    invoice, precisions = records["invoice"], records["precisions"]
    items = rows_of(invoice, "items", ITEMS)
    taxes = rows_of(invoice, "taxes", TAXES)
    line_codes = records["line_codes"]
    if len(line_codes) != len(items):
        raise MappingError(
            N_("{0} lines' codes were looked up for {1} items"),
            len(line_codes),
            len(items),
            field=ITEMS,
        )
    categories = [codes["vat_category"] for codes in line_codes]
    if _NOT_SUBJECT_TO_VAT in categories:
        # Not subject to VAT, all lines or none (BR-O-12, BR-O-11).
        for number, category in enumerate(categories, 1):
            if category != categories[0]:
                raise MappingError(
                    N_(
                        "The VAT category of line {0} is {1} and of line 1 {2}: an invoice not "
                        "subject to VAT ({3}) has no line of another category (BR-O-12)"
                    ),
                    number,
                    category,
                    categories[0],
                    _NOT_SUBJECT_TO_VAT,
                    term="BT-151",
                    field=ITEMS,
                    row=number,
                )
    lines: list[MappedLine] = []
    for number, (item, codes) in enumerate(zip(items, line_codes, strict=True), 1):

        def amount(
            name: str, term: str, item: Mapping[str, object] = item, row: int = number
        ) -> Decimal:
            return signed(number_of(item, name, precisions, "items", term=term, row=row), is_return)

        net_amount = amount("amount", "BT-131")
        quantity = amount("qty", "BT-129")
        if quantity.is_zero() and not net_amount.is_zero():
            # As ERPNext adjusts a rate on a debit note or a return.
            label = ITEM_LABELS["qty"]
            raise MappingError(
                N_(
                    "Line {0} has the quantity 0 and the amount {1}, which an e-invoice can't "
                    "state: enter the quantity whose rate it changes"
                ),
                number,
                net_amount,
                term="BT-129",
                field=label,
                row=number,
            )
        price = number_of(item, "rate", precisions, "items", term="BT-146", row=number)
        if price < 0:
            # An item price can't be negative (BR-27): the quantity takes the sign.
            price, quantity = -price, signed(quantity, True)
        lines.append(
            MappedLine(
                line=InvoiceLine(
                    id=str(number),  # BT-126
                    quantity=quantity,  # BT-129
                    unit_code=codes["unit_code"],  # BT-130
                    net_amount=net_amount,  # BT-131
                    net_price=price,  # BT-146
                    vat_category_code=codes["vat_category"],  # BT-151
                    # BT-152; none where the line is not subject to VAT (BR-O-05).
                    vat_rate=None
                    if codes["vat_category"] == _NOT_SUBJECT_TO_VAT
                    else _line_rate(item, taxes, records, number),
                    item_name=text_of(
                        item,
                        "item_name",
                        term="BT-153",
                        label=ITEM_LABELS["item_name"],
                        row=number,
                    ),
                    item_description=_plain_text(  # BT-154
                        text_of(
                            item,
                            "description",
                            term="BT-154",
                            label=ITEM_LABELS["description"],
                            row=number,
                        )
                    ),
                    seller_item_id=text_of(  # BT-155
                        item,
                        "item_code",
                        term="BT-155",
                        label=ITEM_LABELS["item_code"],
                        row=number,
                    ),
                ),
                amount=net_amount,
                net_amount=amount("net_amount", "BT-116"),
                codes=codes,
                row=number,
            )
        )
    return lines


def mapped_lines(records: Records) -> list[MappedLine]:
    """The invoice's lines as `to_invoice` maps them, at its precisions of amounts, which a
    second time leaves as they are."""
    mapped = {**records, "precisions": amount_precisions(records["precisions"])}
    is_return = ticked(records["invoice"], "is_return", term="BT-3")
    return _lines(mapped, is_return)  # pyright: ignore[reportArgumentType]
