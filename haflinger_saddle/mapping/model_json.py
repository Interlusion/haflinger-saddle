"""Haflinger's model as JSON's data and back, the one place that says how (ADR-004, ADR-005).

`to_data` writes the model as the child that reads a received file hands it back: each group as
an object of its terms, without the missing ones, each repeated group as a list, numbers and
dates as text, and the content of a file the e-invoice holds as its size. `invoice_from_data`
builds the `Invoice` back from that, by the model's own type annotations; the content of a held
file stays empty, as the intake keeps it as a file of its own, and a group whose every term is
empty comes back as missing, which states the same. The JSON is the app's own, so a value the
rebuild can't take is an error of the app, raised as `ValueError` naming the term's path. Both
go once Haflinger reads and writes its model as such data itself.
"""

import dataclasses
import re
import types
import typing
from collections.abc import Mapping
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from haflinger import Invoice

# A number as `str(Decimal)` writes a finite one.
_NUMBER = re.compile(r"-?[0-9]+(\.[0-9]+)?(E[+-]?[0-9]+)?", re.IGNORECASE)


def to_data(value: object) -> object:
    """A model's value as JSON's data: a group as an object of its terms, without the missing
    ones, repeated groups as a list, numbers, dates and codes as text, a file's content as its
    size."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        data: dict[str, object] = {}
        for field in dataclasses.fields(value):
            item = to_data(getattr(value, field.name))
            if item not in (None, [], {}):
                data[field.name] = item
        return data
    if isinstance(value, tuple):
        return [to_data(item) for item in typing.cast(tuple[object, ...], value)]
    if isinstance(value, bytes):
        return f"{len(value)} bytes"
    if isinstance(value, (Decimal, date)):
        return str(value)
    return value


def invoice_from_data(data: Mapping[str, object]) -> Invoice:
    """The model of the e-invoice whose terms `data` holds, as `to_data` wrote them."""
    return _group(Invoice, data, "invoice")


def _group[T](cls: type[T], data: object, path: str) -> T:
    if not isinstance(data, Mapping):
        raise ValueError(f"{path}: a group the JSON doesn't hold as one")  # noqa: TRY004 - one error for any JSON the rebuild can't take
    mapping = typing.cast(Mapping[object, object], data)
    terms = {str(key): value for key, value in mapping.items()}
    names = {field.name for field in dataclasses.fields(typing.cast(Any, cls))}
    if unknown := sorted(set(terms) - names):
        raise ValueError(f"{path}: terms the model doesn't have: {', '.join(unknown)}")
    hints = typing.get_type_hints(cls)
    return cls(
        **{name: _value(hints[name], value, f"{path}.{name}") for name, value in terms.items()}
    )


def _value(hint: object, value: object, path: str) -> object:
    if isinstance(hint, typing.TypeAliasType):
        hint = hint.__value__
    origin = typing.get_origin(hint)
    if origin in (types.UnionType, typing.Union):
        if value is None:
            return None
        (inner,) = [arg for arg in typing.get_args(hint) if arg is not type(None)]
        return _value(inner, value, path)
    if origin is tuple:
        if not isinstance(value, list):
            raise ValueError(f"{path}: a repeated group the JSON doesn't hold as a list")
        item = typing.get_args(hint)[0]
        items = typing.cast(list[object], value)
        return tuple(_value(item, each, f"{path}[{index}]") for index, each in enumerate(items))
    if origin is typing.Literal:
        if value not in typing.get_args(hint):
            raise ValueError(f"{path}: {value!r} is none of the model's values")
        return value
    if isinstance(hint, type) and dataclasses.is_dataclass(hint):
        return _group(hint, value, path)
    if hint is bytes:
        # The child wrote a held file's content as its size; the intake keeps the file.
        return None
    if not isinstance(value, str):
        raise ValueError(f"{path}: {value!r} isn't text")  # noqa: TRY004 - as above
    if hint is str:
        return value
    if hint is Decimal:
        if not _NUMBER.fullmatch(value):
            raise ValueError(f"{path}: {value!r} isn't a number")
        try:
            return Decimal(value)
        except InvalidOperation:
            raise ValueError(f"{path}: {value!r} isn't a number") from None
    if hint is date:
        try:
            return date.fromisoformat(value)
        except ValueError:
            raise ValueError(f"{path}: {value!r} isn't a date") from None
    raise ValueError(f"{path}: a type the rebuild doesn't know ({hint!r})")
