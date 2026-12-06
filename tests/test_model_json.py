"""Haflinger's model as JSON's data and back (ADR-004, ADR-005)."""

import dataclasses
import json

import pytest
from haflinger import Invoice, read_invoice, write_cii
from haflinger.pdf import extract_xml

from haflinger_saddle.mapping.model_json import invoice_from_data, to_data
from haflinger_saddle.tests.received_files import plain_pdf, ubl_invoice

MAX_SIZE = 20 * 1_048_576


def _ubl() -> bytes:
    held = (("lieferschein.pdf", "application/pdf", b"%PDF-1.7"),)
    return ubl_invoice(period=True, prepaid="100.00", held=held, payee="Example Factor AG")


def _written(invoice: Invoice) -> dict[str, object]:
    """The invoice's JSON as the child writes it and the intake keeps it."""
    return json.loads(json.dumps(to_data(invoice), ensure_ascii=False))


def _without_contents(invoice: Invoice) -> Invoice:
    """The invoice as the JSON keeps it: the files it holds without their content, which the
    intake keeps as files of their own."""
    documents = tuple(
        dataclasses.replace(
            document, attachment=dataclasses.replace(document.attachment, content=None)
        )
        if document.attachment is not None
        else document
        for document in invoice.supporting_documents
    )
    return dataclasses.replace(invoice, supporting_documents=documents)


def _read(kind: str) -> Invoice:
    ubl = _ubl()
    if kind == "ubl":
        return read_invoice(ubl, max_size=MAX_SIZE).invoice
    if kind == "cii":
        model = read_invoice(ubl_invoice(period=True), max_size=MAX_SIZE).invoice
        return read_invoice(write_cii(model), max_size=MAX_SIZE).invoice
    pdf = plain_pdf(attachment=("factur-x.xml", ubl))
    return read_invoice(extract_xml(pdf, max_size=MAX_SIZE), max_size=MAX_SIZE).invoice


@pytest.mark.parametrize("kind", ["ubl", "cii", "pdf"])
def test_what_was_read_is_rebuilt_as_the_model(kind: str) -> None:
    read = _read(kind)
    assert invoice_from_data(_written(read)) == _without_contents(read)


def test_the_rebuilt_model_is_typed() -> None:
    rebuilt = invoice_from_data(_written(_read("ubl")))
    assert rebuilt.issue_date is not None
    assert rebuilt.issue_date.isoformat() == "2026-11-02"
    assert rebuilt.totals is not None
    assert str(rebuilt.totals.amount_due) == "257.00"
    assert isinstance(rebuilt.lines, tuple)
    assert str(rebuilt.lines[0].quantity) == "3"


def test_a_term_the_model_does_not_have_is_refused() -> None:
    with pytest.raises(ValueError, match="no_such_term"):
        invoice_from_data({"number": "R-1", "no_such_term": "x"})


def test_a_value_of_the_wrong_kind_is_refused() -> None:
    with pytest.raises(ValueError, match="issue_date"):
        invoice_from_data({"issue_date": "2. November"})
    with pytest.raises(ValueError, match="lines"):
        invoice_from_data({"lines": {"quantity": "3"}})


@pytest.mark.parametrize("text", ["NaN", "Infinity", "-sNaN", " 1_0 "])
def test_a_number_the_child_does_not_write_is_refused(text: str) -> None:
    with pytest.raises(ValueError, match="total_without_vat"):
        invoice_from_data({"totals": {"total_without_vat": text}})


def test_a_number_in_decimals_exponent_form_is_taken() -> None:
    """As `str(Decimal)` may write one."""
    rebuilt = invoice_from_data({"totals": {"total_without_vat": "0E-7"}})
    assert rebuilt.totals is not None
    assert rebuilt.totals.total_without_vat == 0
