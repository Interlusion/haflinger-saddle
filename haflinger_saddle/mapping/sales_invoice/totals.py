"""The allowances, the totals and the VAT breakdown of a sales invoice (REQ-002-PRS-F022)."""

from collections.abc import Mapping
from decimal import ROUND_HALF_UP, Decimal

from haflinger import AllowanceCharge, Totals, VatBreakdown

from haflinger_saddle.mapping.decimals import rounded
from haflinger_saddle.mapping.errors import MappingError, Text
from haflinger_saddle.mapping.sales_invoice.labels import (
    ADVANCES,
    ITEMS,
    LABELS,
    TABLE_LABELS,
    TAXES,
)
from haflinger_saddle.mapping.sales_invoice.lines import MappedLine
from haflinger_saddle.mapping.sales_invoice.records import (
    AMOUNT_PLACES,
    Records,
    number_of,
    rows_of,
    signed,
    text_of,
    ticked,
)
from haflinger_saddle.texts import N_

# BT-98 of the additional discount's allowances: a discount.
_DISCOUNT = "95"


def _booked_taxes(records: Records, is_return: bool) -> Decimal:
    """BT-111: the invoice's tax rows in the company's currency, as ERPNext books them; without
    rows, zero at the field's places."""
    places = records["precisions"]["taxes"]["base_tax_amount_after_discount_amount"]
    return signed(
        sum(
            (
                number_of(
                    tax,
                    "base_tax_amount_after_discount_amount",
                    records["precisions"],
                    "taxes",
                    term="BT-111",
                    row=number,
                )
                for number, tax in enumerate(rows_of(records["invoice"], "taxes", TAXES), 1)
            ),
            Decimal(0).scaleb(-places),
        ),
        is_return,
    )


def vat_groups(
    lines: list[MappedLine],
) -> dict[tuple[str | None, Decimal | None], list[MappedLine]]:
    """The lines by VAT category and rate, in the order they first appear."""
    groups: dict[tuple[str | None, Decimal | None], list[MappedLine]] = {}
    for line in lines:
        key = (line["line"].vat_category_code, line["line"].vat_rate)
        groups.setdefault(key, []).append(line)
    return groups


def vat_breakdown(
    records: Records, lines: list[MappedLine], vat_total: Decimal, is_return: bool
) -> tuple[VatBreakdown, ...]:
    """BG-23, per VAT category and rate: the lines' net amounts, the tax on them at the
    currency's precision, rounded as ERPNext rounds its tax rows, the group with the largest
    taxable amount taking the difference to ERPNext's total taxes, and the exemption reason."""
    groups = vat_groups(lines)
    taxable = {
        key: sum((line["net_amount"] for line in group), Decimal(0))
        for key, group in groups.items()
    }
    precision = records["precisions"]["invoice"]["total_taxes_and_charges"]
    # The invoice's own text, which its print shows, for a group `takes_own_reason` names.
    own_reason = own_exemption_reason(records["invoice"])

    def tax_on(amount: Decimal, rate: Decimal | None) -> Decimal:
        # As ERPNext rounds the tax on the amount it books, which for a return is negative.
        booked = signed(amount, is_return) * (rate or 0) / 100
        return signed(rounded(booked, precision, records["rounding"]), is_return)

    if records["round_row_wise"]:
        tax = {
            key: sum((tax_on(line["net_amount"], key[1]) for line in group), Decimal(0))
            for key, group in groups.items()
        }
    else:
        tax = {key: tax_on(amount, key[1]) for key, amount in taxable.items()}
    difference = vat_total - sum(tax.values(), Decimal(0))
    if not difference.is_zero():
        # A group at 0 % states no tax: the largest group with a rate takes the difference.
        rated = [key for key in taxable if key[1] is not None and not key[1].is_zero()]
        if not rated:
            label = LABELS["total_taxes_and_charges"]
            raise MappingError(
                N_("{0} is {1}, but no line has a VAT rate above zero"),
                Text(label),
                vat_total,
                term="BT-117",
                field=label,
            )
        tax[max(rated, key=lambda key: taxable[key])] += difference
    breakdown: list[VatBreakdown] = []
    for key, group in groups.items():
        reasons = {
            (line["codes"]["exemption_reason_code"], line["codes"]["exemption_reason"])
            for line in group
        }
        if len(reasons) > 1:
            rows = ", ".join(str(line["row"]) for line in group)
            raise MappingError(
                N_(
                    "The lines {0} have the VAT category {1} and rate {2}, but different "
                    "exemption reasons"
                ),
                rows,
                key[0],
                key[1],
                term="BT-121",
                field=ITEMS,
            )
        ((reason_code, reason),) = reasons
        if own_reason is not None and takes_own_reason(group):
            reason = own_reason
        breakdown.append(
            VatBreakdown(
                taxable_amount=taxable[key],  # BT-116
                tax_amount=signed(tax[key], False),  # BT-117
                category_code=key[0],  # BT-118
                # BT-119; 0 where the lines state none, not subject to VAT, as XRechnung
                # requires a rate (BR-DE-14).
                rate=Decimal(0) if key[1] is None else key[1],
                exemption_reason=reason,  # BT-120
                exemption_reason_code=reason_code,  # BT-121
            )
        )
    return tuple(breakdown)


# The invoice's own exemption text, the field ERPNext Germany adds (REQ-002-PRS-F022).
OWN_REASON = "tax_exemption_reason"
OWN_REASON_LABEL = "Tax Exemption Reason"  # ERPNext Germany's, translated by it


def own_exemption_reason(invoice: Mapping[str, object]) -> str | None:
    text = text_of(invoice, OWN_REASON, term="BT-120", label=OWN_REASON_LABEL)
    return text.strip() if text is not None else None


# The VAT categories whose VAT breakdown states an exemption reason, as EN 16931's rules ask;
# the others forbid one (BR-S-10, BR-Z-10, BR-AF-10, BR-AG-10).
EXEMPTION_CATEGORIES = frozenset({"E", "AE", "K", "G", "O"})


def takes_own_reason(group: list[MappedLine]) -> bool:
    """Whether a VAT group states the invoice's own exemption text: its category states an
    exemption reason, and its lines take their category from the invoice's taxes and charges
    template, whose text that field takes, with or without an exemption reason code."""
    return all(
        line["codes"]["vat_category"] in EXEMPTION_CATEGORIES
        and not line["codes"]["from_item_template"]
        for line in group
    )


def states_no_reason(group: list[MappedLine], *, own_reason: bool) -> bool:
    """Whether a VAT group whose category states an exemption reason gets none, neither linked to
    its template nor the invoice's own text (`vat_breakdown`)."""
    first = group[0]["codes"]
    return (
        first["vat_category"] in EXEMPTION_CATEGORIES
        and first["exemption_reason_code"] is None
        and first["exemption_reason"] is None
        and not (own_reason and takes_own_reason(group))
    )


def allowances_of(lines: list[MappedLine]) -> tuple[AllowanceCharge, ...]:
    """BG-20: per VAT category and rate whose lines the additional discount reduced, what it
    took off them."""
    allowances: list[AllowanceCharge] = []
    for (category, rate), group in vat_groups(lines).items():
        amount = sum((line["amount"] - line["net_amount"] for line in group), Decimal(0))
        if not amount.is_zero():
            allowances.append(
                AllowanceCharge(
                    amount=amount,  # BT-92
                    reason_code=_DISCOUNT,  # BT-98
                    vat_category_code=category,  # BT-95
                    vat_rate=rate,  # BT-96
                )
            )
    return tuple(allowances)


def _unless_zero(value: Decimal) -> Decimal | None:
    return None if value.is_zero() else value


def _prepaid(
    records: Records, is_return: bool, currency: str | None, grand_total_places: int
) -> Decimal:
    """BT-113: the advances allocated, in the invoice's currency, and with "Include Payment
    (POS)" the paid amount less the change. The advances as their rows allocate them, which
    ERPNext books: it sums "Total Advance" before it allocates them as it validates. Advances in
    another currency are converted at the grand total field's places, `grand_total_places`, and
    refused where that leaves more than two."""
    invoice, precisions = records["invoice"], records["precisions"]

    def number(name: str) -> Decimal:
        return number_of(invoice, name, precisions, "invoice", term="BT-113")

    advance = sum(
        (
            number_of(row, "allocated_amount", precisions, "advances", term="BT-113", row=index)
            for index, row in enumerate(rows_of(invoice, "advances", ADVANCES), 1)
        ),
        Decimal(0),
    )
    account_currency = text_of(invoice, "party_account_currency", term="BT-113")
    if account_currency != currency and not advance.is_zero():
        rate = number_of(invoice, "conversion_rate", precisions, "invoice", term="BT-113")
        if rate.is_zero():
            label = LABELS["conversion_rate"]
            raise MappingError(N_("{0} is zero"), Text(label), term="BT-113", field=label)
        converted = (advance / rate).quantize(
            Decimal(1).scaleb(-grand_total_places), rounding=ROUND_HALF_UP
        )
        advance = converted.quantize(Decimal(1).scaleb(-AMOUNT_PLACES))
        if advance != converted:
            label = TABLE_LABELS["advances"]["allocated_amount"]
            raise MappingError(
                N_("{0} is {1} {2}, which an e-invoice can't state with {3} decimal places"),
                Text(label),
                converted,
                currency,
                AMOUNT_PLACES,
                term="BT-113",
                field=label,
            )
    if ticked(invoice, "is_pos", term="BT-113"):
        advance += number("paid_amount") - number("change_amount")
    return signed(advance, is_return)


def totals_of(
    records: Records,
    is_return: bool,
    lines: list[MappedLine],
    allowances: tuple[AllowanceCharge, ...],
    *,
    currency: str | None,
    tax_currency: str | None,
    grand_total_places: int,
) -> Totals:
    """BG-22, BT-111 only where the invoice states a tax currency (BT-6); advances in another
    currency converted at `grand_total_places`."""
    invoice, precisions = records["invoice"], records["precisions"]

    def number(name: str, term: str) -> Decimal:
        return signed(number_of(invoice, name, precisions, "invoice", term=term), is_return)

    net_total = number("net_total", "BT-109")
    vat_total = number("total_taxes_and_charges", "BT-110")
    # BT-112 as BR-CO-15 asks: with an additional discount on the grand total, ERPNext keeps the
    # grand total a cent off the net total plus the taxes, which BT-114 then takes.
    total_with_vat = net_total + vat_total
    grand_total = number("grand_total", "BT-115")
    prepaid = _prepaid(records, is_return, currency, grand_total_places)
    rounding = number("rounding_adjustment", "BT-114") + grand_total - total_with_vat
    return Totals(
        line_net_total=sum((line["amount"] for line in lines), Decimal(0)),  # BT-106
        allowance_total=_unless_zero(  # BT-107
            sum((allowance.amount or Decimal(0) for allowance in allowances), Decimal(0))
        ),
        total_without_vat=net_total,
        vat_total=vat_total,
        # BT-111, as ERPNext books the tax rows, which its own total may miss by a cent.
        vat_total_in_tax_currency=_booked_taxes(records, is_return) if tax_currency else None,
        total_with_vat=total_with_vat,  # BT-112
        prepaid_amount=_unless_zero(prepaid),  # BT-113
        rounding_amount=_unless_zero(rounding),  # BT-114
        amount_due=total_with_vat - prepaid + rounding,  # BT-115
    )
