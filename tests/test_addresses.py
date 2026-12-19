"""Addresses (REQ-001-PRS-F011)."""

import pytest
from haflinger import Delivery, Party

from haflinger_saddle.mapping.addresses import address_fields, address_terms, read_address_fields
from haflinger_saddle.mapping.errors import MappingError

# An Address as `as_dict()` gives it, with the fields the mapping reads.
ADDRESS = {
    "address_line1": "Musterstraße 1",
    "address_line2": "Hinterhaus",
    "city": "Berlin",
    "pincode": "10115",
    "state": "Berlin",
    "country": "Germany",
}


# REQ-001-D073
def test_every_field_of_an_address_gives_its_seller_and_buyer_term() -> None:
    party = Party(name="Example GmbH", **address_terms(ADDRESS, "de"))
    assert party.address_line_1 == "Musterstraße 1"  # BT-35, BT-50
    assert party.address_line_2 == "Hinterhaus"  # BT-36, BT-51
    assert party.city == "Berlin"  # BT-37, BT-52
    assert party.post_code == "10115"  # BT-38, BT-53
    assert party.country_subdivision == "Berlin"  # BT-39, BT-54
    assert party.country_code == "DE"  # BT-40, BT-55, the country's code in capitals


# REQ-001-D073
def test_every_field_of_an_address_gives_its_deliver_to_term() -> None:
    delivery = Delivery(**address_terms(ADDRESS, "de"))
    assert (
        delivery.address_line_1,  # BT-75
        delivery.address_line_2,  # BT-76
        delivery.city,  # BT-77
        delivery.post_code,  # BT-78
        delivery.country_subdivision,  # BT-79
        delivery.country_code,  # BT-80
    ) == ("Musterstraße 1", "Hinterhaus", "Berlin", "10115", "Berlin", "DE")


# REQ-001-D075
def test_an_empty_field_gives_an_empty_term() -> None:
    address = {
        "address_line1": "Musterstraße 1",
        "address_line2": "",
        "city": "Berlin",
        "state": "  ",
    }
    terms = address_terms(address, None)
    assert terms["address_line_2"] is None
    assert terms["post_code"] is None
    assert terms["country_subdivision"] is None
    assert terms["country_code"] is None


# REQ-001-D001
def test_a_value_is_taken_as_stored() -> None:
    terms = address_terms({"address_line1": " Musterstraße 1 ", "city": "Berlin"}, "de")
    assert terms["address_line_1"] == " Musterstraße 1 "


def test_a_country_without_its_code_is_refused_naming_it() -> None:
    with pytest.raises(MappingError) as refused:
        address_terms(ADDRESS, None)
    assert refused.value.field == "Country"
    assert "Germany" in refused.value.reason


def test_a_field_that_holds_no_text_is_refused_naming_it() -> None:
    with pytest.raises(MappingError) as refused:
        address_terms({**ADDRESS, "pincode": 10115}, "de")
    assert refused.value.field == "Postal Code"


# REQ-001-D073
def test_an_address_read_from_the_model_gives_each_field_back() -> None:
    party = Party(name="Example GmbH", **address_terms(ADDRESS, "de"))
    assert address_fields(party) == {
        "address_line1": "Musterstraße 1",
        "address_line2": "Hinterhaus",
        "city": "Berlin",
        "pincode": "10115",
        "state": "Berlin",
    }
    assert address_fields(Delivery(city="Berlin")) == {
        "address_line1": None,
        "address_line2": None,
        "city": "Berlin",
        "pincode": None,
        "state": None,
    }


# REQ-001-D074
def test_the_third_line_goes_into_the_second_after_a_comma() -> None:
    party = Party(address_line_2="Hinterhaus", address_line_3="3. OG")
    assert address_fields(party)["address_line2"] == "Hinterhaus, 3. OG"
    assert address_fields(Delivery(address_line_3="3. OG"))["address_line2"] == "3. OG"
    assert address_fields(Delivery(address_line_2=" ", address_line_3=""))["address_line2"] is None


def test_an_address_read_by_the_intake_gives_its_fields() -> None:
    """What the intake read of a party, as the child gives it (ADR-004), back to an Address's
    fields, as the model's would (REQ-003-PRS-F012)."""
    read = {
        "name": "Example Lieferant GmbH",
        "vat_id": "DE123456789",
        "address_line_1": "Lieferweg 1",
        "address_line_3": "3. OG",
        "city": "Berlin",
        "post_code": "10115",
        "country_code": "DE",
    }
    assert read_address_fields(read) == {
        "address_line1": "Lieferweg 1",
        "address_line2": "3. OG",
        "city": "Berlin",
        "pincode": "10115",
        "state": None,
    }
    assert read_address_fields({})["city"] is None
