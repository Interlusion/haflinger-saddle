"""The mapping's refusal: what stops it, with the business term, ERPNext field and row it concerns
where the mapping knows them, so that the app can show it on the document (REQ-001-PRS-F004)."""


class MappingError(Exception):
    """A refusal of the mapping. `field` is the label of the ERPNext field, `row` the row number
    of a line, counted from 1."""

    def __init__(
        self,
        reason: str,
        *,
        term: str | None = None,
        field: str | None = None,
        row: int | None = None,
    ) -> None:
        super().__init__(reason)
        self.reason = reason
        self.term = term
        self.field = field
        self.row = row
