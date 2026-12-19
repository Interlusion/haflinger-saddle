"""Numbers with ERPNext's precision (REQ-001-PRS-NF001)."""

from decimal import Decimal

import pytest

from haflinger_saddle.mapping.decimals import from_stored, to_stored
from haflinger_saddle.mapping.errors import MappingError


# REQ-001-D076, REQ-001-D078
@pytest.mark.parametrize(
    ("stored", "precision", "expected"),
    [
        (0.1, 2, "0.10"),
        (19.99, 2, "19.99"),
        (1234567.89, 2, "1234567.89"),
        (2.5, 3, "2.500"),  # a quantity of three places
        (3.0, 3, "3.000"),  # as `as_dict()` gives a quantity of three
        (3, 0, "3"),
        (-7.5, 2, "-7.50"),  # a return's amount
        (0.0, 2, "0.00"),  # zero is a stored value
        (-0.0, 2, "0.00"),  # as `flt()` rounds a small negative number
        (999999999999.99, 2, "999999999999.99"),  # the largest a column of ERPNext holds
        ("19.99", 2, "19.99"),
        # As ERPNext's number columns keep a float: at nine places, a half away from zero.
        (1e-14, 2, "0.00"),
        (1.0000000025, 9, "1.000000003"),
    ],
)
def test_a_stored_number_reaches_the_model_at_its_fields_precision(
    stored: float | str, precision: int, expected: str
) -> None:
    assert str(from_stored(stored, precision, term="BT-131", field="Amount")) == expected


@pytest.mark.parametrize("empty", [None, ""])
def test_an_empty_stored_number_leaves_the_term_empty(empty: str | None) -> None:
    assert from_stored(empty, 2, term="BT-131", field="Amount") is None


# REQ-001-D079
@pytest.mark.parametrize(
    ("stored", "precision"),
    [
        (3.333, 2),
        (12345678901.123456, 6),  # more digits than a float keeps exactly
        (1e12, 2),  # more than 12 digits before the decimal point
        (1.2345678901234567e19, 2),  # more than nine places at 28 digits hold
        (float("nan"), 2),
        (float("inf"), 2),
        ("not a number", 2),
    ],
)
def test_a_stored_number_the_model_cant_take_as_it_is_is_refused(
    stored: float | str, precision: int
) -> None:
    with pytest.raises(MappingError) as refused:
        from_stored(stored, precision, term="BT-131", field="Amount")
    assert (refused.value.term, refused.value.field) == ("BT-131", "Amount")
    assert refused.value.reason.startswith("Amount ")


@pytest.mark.parametrize(
    ("value", "precision", "expected"),
    [
        ("1.0000", 2, "1.00"),  # kept as 1
        ("19.99", 2, "19.99"),
        ("2.5", 3, "2.500"),
        ("-7.50", 2, "-7.50"),
        ("-0.00", 2, "0.00"),
        ("999999999999.99", 2, "999999999999.99"),
    ],
)
def test_a_number_from_the_model_is_stored_where_the_field_keeps_its_value(
    value: str, precision: int, expected: str
) -> None:
    stored = to_stored(Decimal(value), precision, term="BT-146", field="Rate")
    assert stored == Decimal(value)
    assert str(stored) == expected


# REQ-001-D077
@pytest.mark.parametrize(
    "value",
    [
        "1.2345",  # more places than the field keeps
        "1000000000000.00",  # more than 12 digits before the decimal point
        "1" + "0" * 30,  # more digits than a decimal context of Python's default holds
        "Infinity",
        "NaN",
    ],
)
def test_a_number_the_field_cant_keep_is_reported_with_its_term_and_field(value: str) -> None:
    with pytest.raises(MappingError) as refused:
        to_stored(Decimal(value), 2, term="BT-146", field="Rate")
    assert (refused.value.term, refused.value.field) == ("BT-146", "Rate")
    assert refused.value.reason.startswith("Rate ")
    assert value in refused.value.reason


def test_an_empty_term_stores_nothing() -> None:
    assert to_stored(None, 2, term="BT-146", field="Rate") is None


# REQ-001-D078
def test_a_float_erpnext_left_unrounded_is_taken_as_its_column_keeps_it() -> None:
    # A float's sum, as ERPNext's allocated advances: its number column keeps nine places.
    assert str(from_stored(0.1 + 0.2, 2, term="BT-113", field="Allocated Amount")) == "0.30"
    assert str(from_stored(190.2 - 1e-13, 2, term="BT-113", field="Allocated Amount")) == "190.20"
