"""Addresses, field by field (REQ-001-PRS-F011).

The parts of ERPNext's Address go to the seller's (BT-35 to BT-40), the buyer's (BT-50 to BT-55)
and the deliver-to address (BT-75 to BT-80), which Haflinger's `Party` and `Delivery` name alike,
and back; the model's third line, which the Address lacks, goes into its second. Which Address an
invoice's party uses is the owning spec's.
"""

from collections.abc import Mapping
from typing import TypedDict

from haflinger import Delivery, Party

from haflinger_saddle.mapping.errors import MappingError, Text
from haflinger_saddle.texts import N_

# The labels of the Address's fields, as the form shows them (REQ-001-PRS-F004).
LABELS = {
    "address_line1": "Address Line 1",
    "address_line2": "Address Line 2",
    "city": "City/Town",
    "pincode": "Postal Code",
    "state": "State/Province",
    "country": "Country",
}


class AddressTerms(TypedDict):
    """The address terms of a `Party` or `Delivery`, as keyword arguments for either."""

    address_line_1: str | None
    address_line_2: str | None
    city: str | None
    post_code: str | None
    country_subdivision: str | None
    country_code: str | None


class AddressFields(TypedDict):
    """The fields of ERPNext's Address the terms go back to. The country is a link to the
    Country record whose code the model holds (REQ-001-PRS-F002), so it isn't among them."""

    address_line1: str | None
    address_line2: str | None
    city: str | None
    pincode: str | None
    state: str | None


def _empty(value: str | None) -> bool:
    return value is None or not value.strip()


def _text(address: Mapping[str, object], name: str) -> str | None:
    value = address.get(name)
    if value is None:
        return None
    if not isinstance(value, str):
        raise MappingError(
            N_("{0} holds {1}, not text"),
            Text(LABELS[name]),
            type(value).__name__,
            field=LABELS[name],
        )
    return None if _empty(value) else value


def address_terms(address: Mapping[str, object], country_code: str | None) -> AddressTerms:
    """The terms of an Address, as `as_dict()` gives it, with the code of its Country record,
    which ERPNext keeps in small letters. An empty field, or one of white space only, gives an
    empty term; every other value is taken as stored. A country without its code is refused."""
    country = _text(address, "country")
    code = None if _empty(country_code) else country_code
    if country is not None and code is None:
        raise MappingError(N_('Country "{0}" has no code'), country, field=LABELS["country"])
    return AddressTerms(
        address_line_1=_text(address, "address_line1"),
        address_line_2=_text(address, "address_line2"),
        city=_text(address, "city"),
        post_code=_text(address, "pincode"),
        country_subdivision=_text(address, "state"),
        country_code=code.upper() if code is not None else None,
    )


def address_fields(source: Party | Delivery) -> AddressFields:
    """The fields of an Address from a party's or the delivery's address terms, the third line
    after the second and a comma. Its country is the Country record whose code is in
    `country_code` (REQ-001-PRS-F002)."""
    lines = [
        line
        for line in (source.address_line_2, source.address_line_3)
        if line is not None and line.strip()
    ]
    return AddressFields(
        address_line1=source.address_line_1,
        address_line2=", ".join(lines) if lines else None,
        city=source.city,
        pincode=source.post_code,
        state=source.country_subdivision,
    )


def read_address_fields(read: Mapping[str, object]) -> AddressFields:
    """The fields of an Address from a party as the intake read it, its terms by the model's
    names (ADR-004), as `address_fields` gives them from the model (REQ-003-PRS-F012)."""

    def term(name: str) -> str | None:
        value = read.get(name)
        return None if value is None else str(value)

    return address_fields(
        Party(
            address_line_1=term("address_line_1"),
            address_line_2=term("address_line_2"),
            address_line_3=term("address_line_3"),
            city=term("city"),
            post_code=term("post_code"),
            country_subdivision=term("country_subdivision"),
            country_code=term("country_code"),
        )
    )
