"""Codes from ERPNext's records (REQ-001-PRS-F002) and the VAT category from the tax setup
(REQ-001-PRS-F003).

Currency and country come from their records. The other codes are linked to their records in
ERPNext's code lists: a Common Code applies to the unit of measure, mode of payment or tax
template it stands for. A unit of measure that no code links has the code in its own Common Code
field, which ERPNext fills for its standard units. Where ERPNext holds several versions of a
list, the latest version that links the record counts, so that a newer version imported but not
yet linked leaves the older one's links in force; a code is the code of the records whose code
it is so (REQ-001, Terms). ERPNext's own `get_codes_for` reads only the newest version, linked
or not, so the app doesn't use it.

A record without its code, or with several, is refused; a code from the model that is the code
of no enabled record, or of several, compared exactly, is reported. Both raise `MappingError`,
naming the record or the code, with the business term, field and row the caller gives; what
follows a report is the owning spec's.
"""

import re
from typing import Literal

import frappe

from haflinger_saddle.mapping.errors import MappingError, Text
from haflinger_saddle.texts import N_

UNITS = "urn:cef.eu:names:identifier:Unit"
VAT_CATEGORIES = "urn:cef.eu:names:identifier:5305"
EXEMPTION_REASONS = "urn:cef.eu:names:identifier:VATEX"
PAYMENT_MEANS = "urn:cef.eu:names:identifier:Payment"

LIST_NAMES = {
    UNITS: Text(N_("units")),
    VAT_CATEGORIES: Text(N_("VAT categories")),
    EXEMPTION_REASONS: Text(N_("exemption reasons")),
    PAYMENT_MEANS: Text(N_("payment means")),
}

type Invoice = Literal["Sales Invoice", "Purchase Invoice"]
_TAX_TEMPLATES: dict[str, str] = {
    "Sales Invoice": "Sales Taxes and Charges Template",
    "Purchase Invoice": "Purchase Taxes and Charges Template",
}
ITEM_TAX_TEMPLATE = "Item Tax Template"
# The records a code is looked up for that can be disabled.
_ENABLED_FIELD = {"UOM": "enabled", "Mode of Payment": "enabled", "Currency": "enabled"}
# A record's own field holding its code where no code in the list links it (REQ-001-PRS-F002).
_OWN_FIELD = {"UOM": "common_code"}


def _rank(version: str | None) -> tuple[tuple[int, int | str], ...]:
    """A version's place among others: its runs of digits as numbers, so that 9 comes before
    10 and ISO dates in their order; numbers and text never compared with each other."""
    return tuple(
        (0, int(run)) if run.isdigit() else (1, run)
        for run in re.findall(r"\d+|\D+", version or "")
    )


def _record_links(uri: str, doctype: str, name: str) -> list[tuple[str, str]]:
    """The codes, with their names in the list, that the latest version of the list linking the
    record links it to."""
    common_code = frappe.qb.DocType("Common Code")
    link = frappe.qb.DocType("Dynamic Link")
    code_list = frappe.qb.DocType("Code List")
    rows = (
        frappe.qb.from_(common_code)
        .join(link)
        .on((link.parent == common_code.name) & (link.parenttype == "Common Code"))
        .join(code_list)
        .on(code_list.name == common_code.code_list)
        .select(code_list.version, common_code.common_code, common_code.title)
        .where(
            (code_list.canonical_uri == uri)
            & (link.link_doctype == doctype)
            & (link.link_name == name)
        )
        .run()
    )
    if not rows:
        return []
    latest = max(_rank(version) for version, _, _ in rows)
    return [(code, title) for version, code, title in rows if _rank(version) == latest]


def _code(
    uri: str,
    doctype: str,
    name: str | None,
    *,
    term: str | None,
    field: str | None,
    row: int | None,
) -> tuple[str, str] | None:
    """The code linked to a record, else the one in its own field (`_own_code`), with its name in
    the list; `None` where there is none."""
    if not name:
        raise MappingError(N_("No {0} is set"), Text(doctype), term=term, field=field, row=row)
    links = _record_links(uri, doctype, name)
    codes = sorted({code for code, _ in links})
    if len(codes) > 1:
        raise MappingError(
            N_('{0} "{1}" is linked to several codes in the list of {2}: {3}'),
            Text(doctype),
            name,
            LIST_NAMES[uri],
            ", ".join(codes),
            term=term,
            field=field,
            row=row,
        )
    if not codes:
        own = _own_code(uri, doctype, name)
        return (own, own) if own else None
    # Lists of one version may name a code differently, as in other languages; one of the
    # names, always the same.
    return codes[0], min(title for code, title in links if code == codes[0])


def _required_code(
    uri: str,
    doctype: str,
    name: str | None,
    *,
    term: str | None,
    field: str | None,
    row: int | None,
) -> str:
    code = _code(uri, doctype, name, term=term, field=field, row=row)
    if code is None:
        raw = _raw_own_code(doctype, str(name)) if doctype in _OWN_FIELD else None
        if raw:
            raise MappingError(
                N_(
                    '{0} "{1}" has no code in the list of {2}, and the code "{3}" in its Common '
                    "Code field isn't in the list or is linked to another {0}. An Item Manager "
                    "corrects the code in that field; or, to link one, a System Manager opens the "
                    'Common Code of its code in the list of {2} and adds the {0} under "Applies '
                    'To"'
                ),
                Text(doctype),
                name,
                LIST_NAMES[uri],
                raw,
                term=term,
                field=field,
                row=row,
            )
        raise MappingError(
            N_(
                '{0} "{1}" has no code in the list of {2} nor in its Common Code field. An Item '
                "Manager enters its code in that field; or, to link one, a System Manager opens "
                'the Common Code of its code in the list of {2} and adds the {0} under "Applies '
                'To"'
            )
            if doctype in _OWN_FIELD
            else N_(
                '{0} "{1}" has no code in the list of {2}. To link one, a System Manager opens '
                'the Common Code of its code in the list of {2} and adds the {0} under "Applies '
                'To"'
            ),
            Text(doctype),
            name,
            LIST_NAMES[uri],
            term=term,
            field=field,
            row=row,
        )
    return code[0]


def _raw_own_code(doctype: str, name: str) -> str | None:
    """The code in the record's own field, where its doctype has one, as it stands."""
    field = _OWN_FIELD.get(doctype)
    return (frappe.db.get_value(doctype, name, field) or None) if field else None


def _own_code(uri: str, doctype: str, name: str) -> str | None:
    """The code in the record's own field, where the list holds it and no record is linked to
    it, so that a linked code stays in one place (REQ-001-PRS-F002)."""
    raw = _raw_own_code(doctype, name)
    if raw and _in_list(uri, raw) and not _linked_records(uri, doctype, raw):
        return raw
    return None


def _in_list(uri: str, code: str) -> bool:
    """Whether a version of the list holds the code, compared exactly."""
    common_code = frappe.qb.DocType("Common Code")
    code_list = frappe.qb.DocType("Code List")
    held = (
        frappe.qb.from_(common_code)
        .join(code_list)
        .on(code_list.name == common_code.code_list)
        .select(common_code.common_code)
        .where((code_list.canonical_uri == uri) & (common_code.common_code == code))
        .run(pluck=True)
    )
    return code in held


def code_name(uri: str, code: str) -> str | None:
    """The code's name in the latest version of the list that holds it, compared exactly; None
    where no version holds it or names it."""
    common_code = frappe.qb.DocType("Common Code")
    code_list = frappe.qb.DocType("Code List")
    rows = (
        frappe.qb.from_(common_code)
        .join(code_list)
        .on(code_list.name == common_code.code_list)
        .select(common_code.common_code, common_code.title, code_list.version)
        .where((code_list.canonical_uri == uri) & (common_code.common_code == code))
        .run(as_dict=True)
    )
    # The database compares without regard to case; of the latest version's names, as one per
    # language, the first by its letters, as `_code` takes.
    held = [row for row in rows if row.common_code == code and row.title]
    if not held:
        return None
    latest = max(_rank(row.version) for row in held)
    return min(row.title for row in held if _rank(row.version) == latest)


def named(uri: str, code: str) -> str:
    """The code with its name, as "AE (VAT Reverse charge)", for a message the operator reads
    (REQ-003-PRS-F001); the code alone where no list names it."""
    name = code_name(uri, code)
    return f"{code} ({name})" if name and name != code else code


def _enabled(doctype: str, names: list[str]) -> list[str]:
    enabled = _ENABLED_FIELD.get(doctype)
    if enabled is None or not names:
        return names
    return frappe.get_all(
        doctype, filters={"name": ["in", names], enabled: 1}, pluck="name", order_by="name"
    )


def _records(uri: str, doctype: str, code: str) -> list[str]:
    """The enabled records whose code `code` is, compared exactly: those linked to it, else those
    whose own field holds it, where the list does."""
    linked = _linked_records(uri, doctype, code)
    field = _OWN_FIELD.get(doctype)
    if linked or field is None or not _in_list(uri, code):
        return linked
    own = frappe.get_all(doctype, filters={field: code}, pluck="name")
    # The database compares without regard to case.
    return [
        name
        for name in _enabled(doctype, sorted(own))
        if _raw_own_code(doctype, name) == code and not _record_links(uri, doctype, name)
    ]


def _linked_records(uri: str, doctype: str, code: str) -> list[str]:
    """The enabled records whose code, by the latest version linking them, is `code`."""
    common_code = frappe.qb.DocType("Common Code")
    link = frappe.qb.DocType("Dynamic Link")
    code_list = frappe.qb.DocType("Code List")
    candidates = (
        frappe.qb.from_(common_code)
        .join(link)
        .on((link.parent == common_code.name) & (link.parenttype == "Common Code"))
        .join(code_list)
        .on(code_list.name == common_code.code_list)
        .select(link.link_name)
        .distinct()
        .where(
            (code_list.canonical_uri == uri)
            & (link.link_doctype == doctype)
            & (common_code.common_code == code)
        )
        .run(pluck=True)
    )
    # The database compares without regard to case; a record counts where its own code, by the
    # latest version linking it, is this one.
    return [
        name
        for name in _enabled(doctype, sorted(set(candidates)))
        if {linked for linked, _ in _record_links(uri, doctype, name)} == {code}
    ]


def _record(
    uri: str, doctype: str, code: str, *, term: str | None, field: str | None, row: int | None
) -> str:
    """The one enabled record whose code `code` is, compared exactly."""
    names = _records(uri, doctype, code)
    if not names:
        raise MappingError(
            N_('No enabled {0} has the code "{1}" in the list of {2}'),
            Text(doctype),
            code,
            LIST_NAMES[uri],
            term=term,
            field=field,
            row=row,
        )
    if len(names) > 1:
        raise MappingError(
            N_('{0} enabled {1} records have the code "{2}" in the list of {3}: {4}'),
            len(names),
            Text(doctype),
            code,
            LIST_NAMES[uri],
            ", ".join(names),
            term=term,
            field=field,
            row=row,
        )
    return names[0]


def currency_code(currency: str) -> str:
    """BT-5, BT-6: the currency's name in ERPNext, which is its ISO 4217 code."""
    return currency


def currency_for(
    code: str, *, term: str | None = None, field: str | None = None, row: int | None = None
) -> str:
    """The enabled Currency whose name is the code, compared exactly."""
    if _enabled("Currency", [code]) != [code]:
        raise MappingError(
            N_('No enabled Currency has the code "{0}"'), code, term=term, field=field, row=row
        )
    return code


def country_code(
    country: str | None,
    *,
    term: str | None = None,
    field: str | None = None,
    row: int | None = None,
) -> str:
    """BT-40, BT-55, BT-80: the country's code in ERPNext, in capital letters."""
    code = frappe.db.get_value("Country", country, "code") if country else None
    if not code:
        raise MappingError(
            N_('Country "{0}" has no code'), country, term=term, field=field, row=row
        )
    return code.upper()


def _countries(code: str) -> list[str]:
    """The Countries whose code, in capital letters, is the code, by name."""
    candidates = frappe.get_all("Country", filters={"code": code}, fields=["name", "code"])
    return sorted(c.name for c in candidates if (c.code or "").upper() == code)


def country_name(code: str) -> str | None:
    """The one Country whose code, in capital letters, is the code, as `country_for` takes it;
    None where none or several are."""
    names = _countries(code)
    return names[0] if len(names) == 1 else None


def country_for(
    code: str, *, term: str | None = None, field: str | None = None, row: int | None = None
) -> str:
    """The Country whose code, in capital letters, is the code."""
    names = _countries(code)
    if not names:
        raise MappingError(
            N_('No Country has the code "{0}"'), code, term=term, field=field, row=row
        )
    if len(names) > 1:
        raise MappingError(
            N_('{0} Country records have the code "{1}": {2}'),
            len(names),
            code,
            ", ".join(names),
            term=term,
            field=field,
            row=row,
        )
    return names[0]


def unit_code(
    uom: str | None, *, term: str | None = None, field: str | None = None, row: int | None = None
) -> str:
    """BT-130: the code linked to the unit of measure in the code list of units, else the one in
    its own Common Code field (REQ-001-PRS-F002)."""
    return _required_code(UNITS, "UOM", uom, term=term, field=field, row=row)


def templates_for(doctype: str, category: str) -> list[str]:
    """The tax templates of the doctype, purchase taxes and charges or item tax templates, that
    the VAT category is linked to (REQ-001-PRS-F003, REQ-003-PRS-F020)."""
    return _records(VAT_CATEGORIES, doctype, category)


def uoms_for(code: str) -> list[str]:
    """BT-130: the enabled units of measure that carry the code, linked in the code list of units
    or in their own Common Code field, in their names' order (REQ-003-PRS-F027)."""
    return _records(UNITS, "UOM", code)


def uom_for(
    code: str, *, term: str | None = None, field: str | None = None, row: int | None = None
) -> str:
    return _record(UNITS, "UOM", code, term=term, field=field, row=row)


def payment_means_code(
    mode_of_payment: str | None,
    *,
    term: str | None = None,
    field: str | None = None,
    row: int | None = None,
) -> str:
    """BT-81: the code linked to the mode of payment in the code list of payment means."""
    return _required_code(
        PAYMENT_MEANS, "Mode of Payment", mode_of_payment, term=term, field=field, row=row
    )


def mode_of_payment_for(
    code: str, *, term: str | None = None, field: str | None = None, row: int | None = None
) -> str:
    return _record(PAYMENT_MEANS, "Mode of Payment", code, term=term, field=field, row=row)


def vat_category(
    doctype: str,
    template: str,
    *,
    term: str | None = None,
    field: str | None = None,
    row: int | None = None,
) -> str:
    """BT-95, BT-102, BT-118, BT-151: the VAT category linked to a tax template; never from its
    rate."""
    return _required_code(VAT_CATEGORIES, doctype, template, term=term, field=field, row=row)


def exemption_reason(
    doctype: str,
    template: str,
    *,
    term: str | None = None,
    field: str | None = None,
    row: int | None = None,
) -> tuple[str, str] | None:
    """BT-121 and BT-120: the exemption reason linked to a tax template and its name in the
    list; `None` where none is."""
    return _code(EXEMPTION_REASONS, doctype, template, term=term, field=field, row=row)


def line_tax_template(
    invoice: Invoice,
    taxes_and_charges: str | None,
    item_tax_template: str | None,
    *,
    row: int | None = None,
) -> tuple[str, str]:
    """The tax template a line's VAT category comes from: its item tax template where it has
    one that applies, else the invoice's taxes and charges template."""
    if item_tax_template:
        return ITEM_TAX_TEMPLATE, item_tax_template
    if taxes_and_charges:
        return _TAX_TEMPLATES[invoice], taxes_and_charges
    label = frappe.get_meta(invoice).get_label("taxes_and_charges")
    raise MappingError(
        N_("{0} is empty and the line has no item tax template"), Text(label), field=label, row=row
    )
