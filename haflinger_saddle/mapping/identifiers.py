"""VAT identifiers and IBANs, written one way (REQ-001-PRS-F010).

ERPNext stores them as typed, often with spaces; the e-invoice carries them without, in capital
letters, and the mapping compares them so, in both directions.
"""

import re

# Two letters, then 2 to 12 letters, digits, `+` or `*`, which Ireland's older VAT identifiers
# hold. Whether the letters are a country's code, or `EL`, is BR-CO-9's to check, in Haflinger.
_VAT_ID = re.compile(r"[A-Z]{2}[A-Z0-9+*]{2,12}")


def compact(value: str | None) -> str | None:
    """The identifier without any white space, in capital letters; `None` where nothing is
    left."""
    if value is None:
        return None
    return "".join(value.split()).upper() or None


def vat_id(tax_id: str | None) -> str | None:
    """The tax ID, compacted, where it has the form of a VAT identifier; otherwise `None`."""
    value = compact(tax_id)
    return value if value is not None and _VAT_ID.fullmatch(value) else None


def same(a: str | None, b: str | None) -> bool:
    """Whether two identifiers are the same, compacted; empty ones never are."""
    value = compact(a)
    return value is not None and value == compact(b)
