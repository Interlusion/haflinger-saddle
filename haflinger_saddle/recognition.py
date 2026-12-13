"""The company an e-invoice is for, and its supplier, recognized from what the intake read
(REQ-003-PRS-F010, REQ-003-PRS-F011).

Each is found as exactly one record, by the steps the spec names in order; a step that finds
several, or a supplier whose tax ID contradicts the e-invoice, gives a reason instead. VAT
identifiers and IBANs are compared compacted (REQ-001-PRS-F010), tax numbers and names exactly as
they are stored (REQ-003, Terms). What the e-invoice says is returned as it is; the intake escapes
it where it shows it.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import frappe
from frappe import _

from haflinger_saddle.mapping.identifiers import compact, same
from haflinger_saddle.mapping.purchase_invoice import as_data


@dataclass(frozen=True)
class Found:
    """The record recognized, or `None` with the reason; a warning beside a record found."""

    name: str | None
    reason: str | None = None
    warning: str | None = None


def company(values: Mapping[str, Any]) -> Found:
    """The company the e-invoice is for: by the buyer's VAT identifier (BT-48) where it states
    one; else by the buyer's name (BT-44), else the site's only company, with a warning that names
    the buyer (REQ-003-PRS-F010)."""
    buyer: Mapping[str, Any] = values.get("buyer") or {}
    companies = frappe.get_all("Company", fields=["name", "company_name", "tax_id"])
    if vat_id := compact(buyer.get("vat_id")):
        found = [row.name for row in companies if same(row.tax_id, vat_id)]
        if len(found) == 1:
            return Found(found[0])
        what = _("the buyer's VAT identifier {0}").format(vat_id)
        return Found(None, _company_reason(found, what))
    name = buyer.get("name")
    found = [row.name for row in companies if name and row.company_name == name]
    if len(found) == 1:
        return Found(found[0])
    if not found and len(companies) == 1:
        only = companies[0].name
        warning = _("The e-invoice names the buyer {0}; it was taken for {1}, the only company.")
        return Found(only, warning=warning.format(name or _("(none)"), only))
    return Found(None, _company_reason(found, _("the buyer's name {0}").format(name)))


def _company_reason(found: list[str], what: str) -> str:
    if found:
        return _("company not recognized: several companies have {0}: {1}").format(
            what, ", ".join(found)
        )
    return _("company not recognized: no company has {0}").format(what)


def supplier(values: Mapping[str, Any]) -> Found:
    """The supplier, by the seller's VAT identifier (BT-31), then its tax number (BT-32), then
    its name (BT-27), then the account of a credit transfer (BT-84) where the e-invoice names no
    other payee (BG-10); the next step only where one finds none. A supplier found by name or
    account whose tax ID is set and is neither BT-31 nor BT-32, where the e-invoice states one,
    isn't recognized (REQ-003-PRS-F011). Disabled suppliers and bank accounts don't count, nor
    does an e-mail's sender."""
    seller: Mapping[str, Any] = values.get("seller") or {}
    vat_id, number, name = (
        compact(seller.get("vat_id")),
        seller.get("tax_registration_id"),
        seller.get("name"),
    )
    suppliers = frappe.get_all(
        "Supplier", filters={"disabled": 0}, fields=["name", "supplier_name", "tax_id"]
    )

    # A tax number or name as a supplier created from an e-invoice holds it (REQ-003-PRS-NF004).
    numbers = {number, as_data(str(number))} if number else set()
    names = {name, as_data(str(name))} if name else set()

    def is_number(row: Any) -> bool:
        return row.tax_id in numbers

    def contradicts(row: Any) -> bool:
        stated = vat_id or number
        return bool(row.tax_id and stated and not same(row.tax_id, vat_id) and not is_number(row))

    steps: list[tuple[str, Callable[[Any], bool], bool]] = []
    if vat_id:
        steps.append(
            (
                _("the seller's VAT identifier {0}").format(vat_id),
                lambda row: same(row.tax_id, vat_id),
                False,
            )
        )
    if number:
        steps.append(
            (
                _("the seller's tax number {0}").format(number),
                is_number,
                False,
            )
        )
    if name:
        steps.append(
            (
                _("the seller's name {0}").format(name),
                lambda row: row.supplier_name in names,
                True,
            )
        )
    accounts = _accounts(values, seller)
    if accounts:
        owners = _account_owners(accounts)
        what = _("the account {0}").format(", ".join(sorted(accounts)))
        steps.append((what, lambda row: row.name in owners, True))
    for what, matches, checked in steps:
        found = [row for row in suppliers if matches(row)]
        if len(found) > 1:
            names = ", ".join(row.name for row in found)
            return Found(
                None,
                _("supplier not recognized: several suppliers have {0}: {1}").format(what, names),
            )
        if found:
            row = found[0]
            if checked and contradicts(row):
                reason = _("supplier not recognized: {0}, by {1}, has the tax ID {2}, not {3}")
                return Found(None, reason.format(row.name, what, row.tax_id, vat_id or number))
            return Found(row.name)
    return Found(None, _("supplier not recognized by VAT identifier, tax number, name or account"))


def _accounts(values: Mapping[str, Any], seller: Mapping[str, Any]) -> set[str]:
    """The IBANs of the e-invoice's credit transfers (BT-84), compacted; none where it names a
    payee (BG-10) other than the seller."""
    payee: Mapping[str, Any] = values.get("payee") or {}
    if payee and payee.get("name") != seller.get("name"):
        return set()
    instructions: Mapping[str, Any] = values.get("payment_instructions") or {}
    transfers: Iterable[Mapping[str, Any]] = instructions.get("credit_transfers") or ()
    return {account for transfer in transfers if (account := compact(transfer.get("account_id")))}


def _account_owners(accounts: set[str]) -> set[str]:
    """The suppliers holding one of the accounts."""
    return {party for party, held in held_accounts().items() if held & accounts}


def held_accounts(supplier: str | None = None) -> dict[str, set[str]]:
    """The accounts each supplier, or the one given, holds in its bank accounts that aren't
    disabled, as IBAN or account number, compacted: what recognizes a supplier by account and
    what the IBAN warning counts as known (REQ-003-PRS-F011, REQ-003-PRS-F019)."""
    filters = {"party_type": "Supplier", "disabled": 0}
    if supplier:
        filters["party"] = supplier
    rows = frappe.get_all(
        "Bank Account", filters=filters, fields=["party", "iban", "bank_account_no"]
    )
    held: dict[str, set[str]] = {}
    for row in rows:
        for value in (row.iban, row.bank_account_no):
            if account := compact(value):
                held.setdefault(row.party, set()).add(account)
    return held
