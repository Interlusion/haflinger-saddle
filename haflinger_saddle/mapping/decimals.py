"""Numbers with ERPNext's precision (REQ-001-PRS-NF001).

ERPNext keeps a number at its field's precision and hands it to Python as a float. The float's
shortest representation, `repr`, is the decimal ERPNext keeps, for numbers of up to 15
significant digits, which covers any amount or quantity on an invoice. A float is taken as
ERPNext's number columns keep it, at nine places, rounded half away from zero as the database
rounds: so one ERPNext computed without rounding, such as an allocated advance of
`190.19999999999993`, is `190.2`. Where more than 15 digits remain, it is refused. The number
goes from there to a `Decimal`, with no float arithmetic. A number taken or stored is never
rounded beyond that: one with more places than its field keeps, or more digits before the decimal
point than ERPNext's number columns hold, is refused, in either direction, naming its business
term and field. Only `rounded` rounds: an amount ERPNext computes, by the site's rounding method,
for a mapping to tell what ERPNext's amount will be; ERPNext computes it in floats, which can
round a half cent the other way.
"""

from decimal import ROUND_HALF_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation

from haflinger_saddle.mapping.errors import MappingError, Text
from haflinger_saddle.texts import N_

# ERPNext's number columns, decimal(21,9), hold 12 digits before the decimal point.
_DIGITS_BEFORE_POINT = 12
_COLUMN_LIMIT = Decimal(10) ** _DIGITS_BEFORE_POINT
# A float's `repr` is the decimal it was made from, for up to this many significant digits.
_FLOAT_DIGITS = 15
# The places ERPNext's number columns, decimal(21,9), keep after the decimal point.
_PLACES = 9
_COLUMN_PLACES = Decimal(1).scaleb(-_PLACES)
# Frappe's rounding method where System Settings name none.
DEFAULT_ROUNDING = "Banker's Rounding (legacy)"
# Frappe's rounding methods, as `decimal` rounds a positive number; Frappe's default, banker's
# rounding (legacy), rounds a half up, to the even number only at no places.
_ROUNDINGS = {"Banker's Rounding": ROUND_HALF_EVEN, "Commercial Rounding": ROUND_HALF_UP}


def _at_precision(value: Decimal, precision: int, *, term: str, field: str) -> Decimal:
    if not value.is_finite():
        raise MappingError(
            N_("{0} holds no number ({1})"), Text(field), value, term=term, field=field
        )
    if abs(value) >= _COLUMN_LIMIT:
        raise MappingError(
            N_("{0} holds more than {1} digits before the decimal point ({2})"),
            Text(field),
            _DIGITS_BEFORE_POINT,
            value,
            term=term,
            field=field,
        )
    exact = value.quantize(Decimal(1).scaleb(-precision))
    if exact != value:
        raise MappingError(
            N_("{0} holds more than {1} decimal places ({2})"),
            Text(field),
            precision,
            value,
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
        # As the column keeps it (REQ-001-PRS-NF001); a number it can't hold is refused below.
        places = number.as_tuple().exponent
        if isinstance(places, int) and places < -_PLACES and abs(number) < _COLUMN_LIMIT:
            number = number.quantize(_COLUMN_PLACES, rounding=ROUND_HALF_UP)
        if len(number.normalize().as_tuple().digits) > _FLOAT_DIGITS:
            raise MappingError(
                N_("{0} holds more than {1} significant digits ({2})"),
                Text(field),
                _FLOAT_DIGITS,
                repr(value),
                term=term,
                field=field,
            )
    else:
        try:
            number = Decimal(value)
        except InvalidOperation:
            raise MappingError(
                N_("{0} holds no number ({1})"), Text(field), repr(value), term=term, field=field
            ) from None
    return _at_precision(number, precision, term=term, field=field)


def to_stored(value: Decimal | None, precision: int, *, term: str, field: str) -> Decimal | None:
    """The number to store from the model, at the field's precision (`1.0000` in a field of two
    places as `Decimal("1.00")`), where the field keeps its value; `None` for an empty term."""
    if value is None:
        return None
    return _at_precision(value, precision, term=term, field=field)


def rounded(value: Decimal, precision: int, method: str) -> Decimal:
    """The value rounded at the precision as Frappe's `rounded` rounds it by the site's method,
    as ERPNext rounds an amount it computes, both mappings alike."""
    rounding = _ROUNDINGS.get(method)
    if rounding is None:
        rounding = ROUND_HALF_EVEN if precision == 0 else ROUND_HALF_UP
        # Up, toward the larger number: for a negative one, toward zero.
        rounding = ROUND_HALF_DOWN if value < 0 and precision else rounding
    return value.quantize(Decimal(1).scaleb(-precision), rounding=rounding)
