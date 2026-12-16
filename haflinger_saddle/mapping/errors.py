"""The mapping's refusal: what stops it, with the business term, ERPNext field and row it concerns
where the mapping knows them, so that the app can show it on the document (REQ-001-PRS-F004).

A refusal is a text marked for translation, with its values as placeholders, and is translated
where the app shows it (REQ-001-PRS-NF004): the mapping runs without Frappe."""

from collections.abc import Callable


class Text(str):
    """A value of a text that is a text to translate too, such as an ERPNext field's label or a
    code list's name."""

    __slots__ = ()


class Said:
    """A text marked for translation, with its values: shown as they stand, but a `Text`
    translated and a `Said` or refusal said in turn."""

    def __init__(self, text: str, *values: object) -> None:
        self.text = text
        self.values = values

    def said(self, translate: Callable[[str], str]) -> str:
        """The text in the language `translate` gives, as Frappe's `_`."""
        return translate(self.text).format(*(_said(value, translate) for value in self.values))

    def __str__(self) -> str:
        return self.said(str)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Said) and (self.text, self.values) == (other.text, other.values)

    def __hash__(self) -> int:
        return hash((self.text, self.values))

    def __repr__(self) -> str:
        return f"Said({self.text!r}, *{self.values!r})"


def _said(value: object, translate: Callable[[str], str]) -> str:
    if isinstance(value, Text):
        # Without the white space some translations put around a label.
        return translate(value).strip()
    if isinstance(value, Said | MappingError):
        return value.said(translate)
    return str(value)


class MappingError(Exception):
    """A refusal of the mapping: a text marked for translation and its values, as `Said`. `field`
    is the label of the ERPNext field, `row` the row number of a line, counted from 1. Its
    `reason`, as `str()`, is in English."""

    def __init__(
        self,
        text: str,
        *values: object,
        term: str | None = None,
        field: str | None = None,
        row: int | None = None,
    ) -> None:
        self.message = Said(text, *values)
        self.reason = str(self.message)
        super().__init__(self.reason)
        self.term = term
        self.field = field
        self.row = row

    def said(self, translate: Callable[[str], str]) -> str:
        """The reason in the language `translate` gives, as Frappe's `_`."""
        return self.message.said(translate)

    def __reduce__(self) -> tuple[object, ...]:
        # As made, not from the English reason, whose values may hold braces.
        return (_refusal, (self.message.text, self.message.values, self.term, self.field, self.row))

    def at(self, *, term: str | None, field: str | None, row: int | None) -> MappingError:
        """The same refusal, of another term, field or row."""
        return MappingError(
            self.message.text, *self.message.values, term=term, field=field, row=row
        )


def _refusal(
    text: str, values: tuple[object, ...], term: str | None, field: str | None, row: int | None
) -> MappingError:
    """A refusal made again, as a copy or `pickle` makes it."""
    return MappingError(text, *values, term=term, field=field, row=row)
