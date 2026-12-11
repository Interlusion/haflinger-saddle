"""Texts marked for translation where they are written, and translated where they are shown
(REQ-001-PRS-NF004)."""


def N_(text: str) -> str:  # noqa: N802, the name Frappe's extraction looks for
    """Marks a text for translation without translating it: Frappe translates it where it shows
    it, as a custom field's label, or the app where it shows it, as `_(label)`."""
    return text
