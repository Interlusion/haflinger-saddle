"""Texts marked for translation where they are written, and translated where they are shown
(REQ-001-PRS-NF004)."""


def N_(text: str) -> str:  # noqa: N802, the name Frappe's extraction looks for
    """Marks a text for translation without translating it: Frappe translates it where it shows
    it, as a custom field's label, or the app where it shows it, as `_(label)`."""
    return text


# The reading's own words, written by modules that run without Frappe (`reading`,
# `reading_child`) and translated by the intake as it stores them; around them, Haflinger's
# reason stays as Haflinger wrote it.
EMBEDDED = N_("the PDF's embedded invoice: {0}")
EMBEDDED_PDF = N_("the PDF's embedded invoice is a PDF itself")
VALUES_TOO_LARGE = N_("what was read is larger than {0} MB")
NO_TIME_LEFT = N_("no time was left for it")
TIME_ENDED = N_("the time limit ended it")
READING = (EMBEDDED, EMBEDDED_PDF, VALUES_TOO_LARGE, NO_TIME_LEFT, TIME_ENDED)

# Who may change a record the boxes of the invoices' forms lead to, by role, where the user may
# not (REQ-002-PRS-F018, REQ-003-PRS-F026); "System Manager" for any other.
MAY_NOT_CHANGE = N_("You may not change this {0}; someone with the role {1} may.")
WHO_MAY = {
    "Sales Invoice": "Accounts User",
    "Purchase Invoice": "Accounts User",
    "Customer": "Sales Master Manager",
    "Contact": "Sales User",
    "Address": "Sales User",
    "Company": "Accounts Manager",
    "Bank Account": "Accounts Manager",
}
