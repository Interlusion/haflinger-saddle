"""Numbers with ERPNext's precision (REQ-001-PRS-NF001).

ERPNext keeps a number at its field's precision and hands it to Python as a float. The float's
shortest representation, `repr`, is the decimal ERPNext keeps, for numbers of up to 15
significant digits, which covers any amount or quantity on an invoice; a float with more is
refused. The number goes from there to a `Decimal`, with no float arithmetic. A number is never
rounded on the way: one with more places than its field keeps, or more digits before the
decimal point than ERPNext's number columns hold, is refused, in either direction, naming its
business term and field.
"""

from decimal import Decimal, InvalidOperation

from haflinger_saddle.mapping.errors import MappingError

# ERPNext's number columns, decimal(21,9), hold 12 digits before the decimal point.
_DIGITS_BEFORE_POINT = 12
# A float's `repr` is the decimal it was made from, for up to this many significant digits.
_FLOAT_DIGITS = 15


def _at_precision(value: Decimal, precision: int, *, term: str, field: str) -> Decimal:
    if not value.is_finite():
        raise MappingError(f"{field} holds no number ({value})", term=term, field=field)
    if abs(value) >= Decimal(10) ** _DIGITS_BEFORE_POINT:
        raise MappingError(
            f"{field} holds more than {_DIGITS_BEFORE_POINT} digits before the decimal point "
            f"({value})",
            term=term,
            field=field,
        )
    exact = value.quantize(Decimal(1).scaleb(-precision))
    if exact != value:
        raise MappingError(
            f"{field} holds more than {precision} decimal places ({value})",
            term=term,
            field=field,
        )
    # A zero has no sign on an invoice; `flt()` gives -0.0 for a small negative number.
    return exact.copy_abs() if exact.is_zero() else exact


def from_stored(
    value: float | str | None, precision: int, *, term: str, field: str
) -> Decimal | None:
    """The number ERPNext keeps, as a `Decimal` at the field's precision (`2.5` in a field of
    three places as `Decimal("2.500")`); `None` for an empty field."""
    if value is None or value == "":
        return None
    if isinstance(value, float):
        number = Decimal(repr(value))
        if len(number.as_tuple().digits) > _FLOAT_DIGITS:
            raise MappingError(
                f"{field} holds more than {_FLOAT_DIGITS} significant digits ({value!r})",
                term=term,
                field=field,
            )
    else:
        try:
            number = Decimal(value)
        except InvalidOperation:
            raise MappingError(
                f"{field} holds no number ({value!r})", term=term, field=field
            ) from None
    return _at_precision(number, precision, term=term, field=field)


def to_stored(value: Decimal | None, precision: int, *, term: str, field: str) -> Decimal | None:
    """The number to store from the model, at the field's precision (`1.0000` in a field of two
    places as `Decimal("1.00")`), where the field keeps its value; `None` for an empty term."""
    if value is None:
        return None
    return _at_precision(value, precision, term=term, field=field)
