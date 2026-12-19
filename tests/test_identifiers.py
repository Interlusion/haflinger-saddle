"""Identifiers written one way (REQ-001-PRS-F010)."""

import pytest

from haflinger_saddle.mapping.identifiers import compact, same, vat_id


# REQ-001-D069
def test_a_tax_id_reaches_the_model_without_spaces() -> None:
    assert compact("DE 123 456 789") == "DE123456789"


# REQ-001-D069
def test_an_iban_in_groups_of_four_reaches_the_model_without_spaces() -> None:
    assert compact("DE79 0000 0000 1234 5678 90") == "DE79000000001234567890"


def test_any_white_space_goes_and_letters_become_capitals() -> None:
    assert compact("\tde79\u00a00000 0000\n1234 5678 90 ") == "DE79000000001234567890"


@pytest.mark.parametrize("empty", [None, "", "  "])
def test_an_empty_identifier_is_none(empty: str | None) -> None:
    assert compact(empty) is None


# REQ-001-D070
@pytest.mark.parametrize(
    ("tax_id", "expected"),
    [
        ("de123456789", "DE123456789"),
        ("DE 123 456 789", "DE123456789"),
        ("EL123456789", "EL123456789"),
        ("ATU12345678", "ATU12345678"),
        ("NL123456789B01", "NL123456789B01"),
        ("XX12", "XX12"),  # the form only: BR-CO-9 checks the prefix
        ("IE1+23456X", "IE1+23456X"),  # Ireland's older form
        ("ie 1*23456x", "IE1*23456X"),
        ("CHE-123.456.789 MWST", None),  # a Swiss UID, not in this form
        ("12/345/67890", None),  # a German tax number
        ("DE1", None),  # too short
        ("DE1234567890123", None),  # too long
        ("D1234567890", None),
        (None, None),
    ],
)
def test_a_tax_id_counts_as_a_vat_identifier_only_in_that_form(
    tax_id: str | None, expected: str | None
) -> None:
    assert vat_id(tax_id) == expected


# REQ-001-D071
def test_an_incoming_vat_identifier_with_spaces_matches_the_same_stored_without() -> None:
    assert same("DE 123 456 789", "de123456789")
    assert same("DE79 0000 0000 1234 5678 90", "DE79000000001234567890")


def test_different_or_empty_identifiers_dont_match() -> None:
    assert not same("DE123456789", "DE123456780")
    assert not same(None, None)
    assert not same("", " ")
