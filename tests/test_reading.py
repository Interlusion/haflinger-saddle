"""Received files read through Haflinger in a child process (REQ-003-PRS-F005, REQ-003-PRS-F008,
ADR-004), and what is an XML file or a PDF (REQ-003, Terms)."""

import dataclasses
import json
import subprocess
import sys
from pathlib import Path
from typing import NoReturn

import pytest
from haflinger import Invoice, TimeLimitError, read_invoice, write_cii

from haflinger_saddle import reading, reading_child
from haflinger_saddle.mapping.errors import MappingError
from haflinger_saddle.mapping.purchase_invoice import invoice_of_read
from haflinger_saddle.tests.received_files import plain_pdf, ubl_invoice


@pytest.mark.parametrize(
    ("content", "kind"),
    [
        (b'<?xml version="1.0"?><Invoice/>', "xml"),
        (b"\xef\xbb\xbf \r\n\t<Invoice/>", "xml"),
        (b"\xff\xfe" + '<?xml version="1.0" encoding="UTF-16"?><a/>'.encode("utf-16-le"), "xml"),
        (b"\xfe\xff" + "<a/>".encode("utf-16-be"), "xml"),
        (b"<rsm:CrossIndustryInvoice/>", "xml"),
        (b"<html><body/></html>", None),
        (b"  <HTML>", None),
        (b"<!DOCTYPE html>", None),
        (b"< a/>", None),
        (b"%PDF-1.7\n", "pdf"),
        (b"\x00" * 1000 + b"%PDF-1.4", "pdf"),
        (b"\x00" * 1020 + b"%PDF-1.4", None),
        (b"PK\x03\x04", None),
        (b"", None),
    ],
)
def test_an_xml_file_or_a_pdf_is_told_by_its_content(content: bytes, kind: str | None) -> None:
    assert reading.kind(content) == kind


def test_an_xml_invoice_is_read_with_its_findings() -> None:
    read = reading.read_file(ubl_invoice(dropped=True), timeout=60)
    assert read.values["number"] == "UBL-2026-001"
    assert read.values["totals"]["amount_due"] == "357.00"
    listed = [(finding["list"], finding["rule"]) for finding in read.findings]
    assert ("Reading", "HAFL-DROPPED") in listed
    assert ("German VAT check", "BR-DE-TMP-32") in listed
    (dropped,) = [finding for finding in read.findings if finding["list"] == "Reading"]
    assert (dropped["flag"], dropped["terms"]) == ("warning", ["BT-20"])


# REQ-001-D067
def test_the_german_check_runs_for_a_seller_in_germany_only() -> None:
    french = ubl_invoice().replace(
        b"<cbc:IdentificationCode>DE</cbc:IdentificationCode>",
        b"<cbc:IdentificationCode>FR</cbc:IdentificationCode>",
        1,
    )
    read = reading.read_file(french, timeout=60)
    assert {finding["list"] for finding in read.findings} <= {"Reading", "Official rules"}


# REQ-003-D077
def test_checks_out_of_time_give_no_verdict(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reading, "CHECK_TIME_LIMIT", 0.001)
    read = reading.read_file(ubl_invoice(), timeout=60)
    verdicts = {finding["list"]: finding["flag"] for finding in read.findings}
    assert verdicts == {"Official rules": "no verdict", "German VAT check": "no verdict"}


def test_a_pdf_is_read_from_the_xml_it_holds() -> None:
    pdf = plain_pdf(attachment=("factur-x.xml", ubl_invoice(dropped=True)))
    read = reading.read_file(pdf, timeout=60)
    assert read.values["number"] == "UBL-2026-001"
    assert ("Reading", "HAFL-DROPPED") in [(f["list"], f["rule"]) for f in read.findings]


def test_a_pdf_whose_invoice_is_refused_says_so() -> None:
    pdf = plain_pdf(attachment=("factur-x.xml", b"<Rechnung/>"))
    with pytest.raises(reading.Refused, match=r"^the PDF's embedded invoice: "):
        reading.read_file(pdf, timeout=60)


def test_an_xml_file_haflinger_refuses_gives_its_reason() -> None:
    with pytest.raises(reading.Refused, match=r"."):
        reading.read_file(b"<Rechnung/>", timeout=60)


def test_a_pdf_without_an_e_invoice_is_none() -> None:
    with pytest.raises(reading.NotAnEInvoice, match=r"."):
        reading.read_file(plain_pdf(), timeout=60)
    # An XML under a name the standards don't give the invoice is none either (HAFL-ITEM-014).
    with pytest.raises(reading.NotAnEInvoice, match=r"."):
        reading.read_file(plain_pdf(attachment=("invoice.xml", ubl_invoice())), timeout=60)


def test_a_pdf_haflinger_can_not_read_is_refused() -> None:
    """It may hold an invoice, so it isn't "no e-invoice" (HAFL-ITEM-014)."""
    with pytest.raises(reading.Refused, match=r"PDF"):
        reading.read_file(b"%PDF-1.7\n broken", timeout=60)


# REQ-003-D072
def test_a_file_haflinger_finds_too_large_is_too_large(monkeypatch: pytest.MonkeyPatch) -> None:
    """A PDF under the limit whose invoice unpacks beyond it, and an XML file beyond it, the limit
    lowered (REQ-003-PRS-F007, HAFL-ITEM-014)."""
    monkeypatch.setattr(reading, "MAX_SIZE", 8000)
    pdf = plain_pdf(attachment=("factur-x.xml", large_xml()), compressed=True)
    assert len(pdf) < reading.MAX_SIZE
    with pytest.raises(reading.TooLarge, match=r"factur-x\.xml"):
        reading.read_file(pdf, timeout=60)
    with pytest.raises(reading.TooLarge, match=r"."):
        reading.read_file(large_xml(), timeout=60)


def large_xml() -> bytes:
    """An XML invoice of over 20,000 bytes, most of them white space."""
    return ubl_invoice().replace(b"</Invoice>", b" " * 20_000 + b"</Invoice>")


def test_a_reading_over_its_time_is_ended() -> None:
    with pytest.raises(reading.OutOfTime):
        reading.read_file(ubl_invoice(), timeout=0.001)


def test_a_child_that_dies_stops_the_reading_with_its_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reading, "CHILD", "haflinger_saddle.no_such_module")
    with pytest.raises(reading.Stopped, match=r"exit code 1: .*no_such_module"):
        reading.read_file(ubl_invoice(), timeout=60)


def test_the_child_ignores_modules_in_the_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "json.py").write_text("raise SystemExit(3)\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert reading.read_file(ubl_invoice(), timeout=60).values["number"] == "UBL-2026-001"


def test_what_was_read_is_plain_data_for_the_intake() -> None:
    data = reading.read_file(ubl_invoice(period=True, prepaid="100.00"), timeout=60).values
    assert data["number"] == "UBL-2026-001"
    assert data["issue_date"] == "2026-11-02"
    assert data["payment_terms"] == "Zahlbar innerhalb von 30 Tagen"
    assert data["invoicing_period"] == {"start": "2026-10-01", "end": "2026-10-31"}
    assert data["totals"]["prepaid_amount"] == "100.00"
    assert data["seller"]["name"] == "Example Lieferant GmbH"
    assert data["lines"][0]["quantity"] == "3"
    # Missing terms and empty groups are left out.
    assert "buyer_reference" in data
    assert "payee" not in data
    assert "notes" not in data


def test_the_files_an_e_invoice_holds_come_back_whole() -> None:
    content = bytes(range(256)) * 4
    held = (("../lieferschein.pdf", "application/pdf", content), ("zeiten.csv", "text/csv", b"a;b"))
    read = reading.read_file(ubl_invoice(held=held), timeout=60)
    assert read.held == (
        reading.Held("../lieferschein.pdf", "application/pdf", content),
        reading.Held("zeiten.csv", "text/csv", b"a;b"),
    )
    # What was read leaves a held file's content out: the intake keeps the file.
    documents = read.values["supporting_documents"]
    assert "content" not in documents[0]["attachment"]


def test_the_xml_read_is_named_by_its_checksum() -> None:
    """So that a PDF and an XML file of one e-mail can be told the same e-invoice or not."""
    xml = ubl_invoice()
    from_xml = reading.read_file(xml, timeout=60)
    from_pdf = reading.read_file(plain_pdf(attachment=("factur-x.xml", xml)), timeout=60)
    other = reading.read_file(
        plain_pdf(attachment=("factur-x.xml", ubl_invoice(prepaid="1.00"))), timeout=60
    )
    assert from_xml.xml_sha256 == from_pdf.xml_sha256 != other.xml_sha256
    assert len(from_xml.xml_sha256) == 64


# REQ-003-D077
def test_what_was_read_is_kept_where_the_time_ends_during_a_check() -> None:
    read_line = {
        "outcome": "read",
        "values": {"number": "R-1"},
        "findings": [],
        "checks": ["Official rules", "German VAT check"],
        "held": [],
        "xml_sha256": "0" * 64,
    }
    rules = {"findings": [{"list": "Official rules", "flag": "warning", "rule": "BR-1"}]}
    stdout = json.dumps(read_line).encode() + b"\n" + json.dumps(rules).encode() + b'\n{"find'
    read = reading.outcome(stdout, ended=True, error="")
    assert read.values == {"number": "R-1"}
    assert [(f["list"], f["flag"]) for f in read.findings] == [
        ("Official rules", "warning"),
        ("German VAT check", "no verdict"),
    ]


def test_a_child_ended_before_it_read_anything_is_out_of_time() -> None:
    with pytest.raises(reading.OutOfTime):
        reading.outcome(b'{"outc', ended=True, error="")


def test_an_error_while_waiting_for_the_child_ends_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """As when RQ's own timeout ends the job: the child doesn't outlive the wait."""
    children: list[subprocess.Popen[bytes]] = []

    def interrupted(self: subprocess.Popen[bytes], *_: object, **__: object) -> NoReturn:
        children.append(self)
        raise RuntimeError("the job's time is up")

    monkeypatch.setattr(subprocess.Popen, "communicate", interrupted)
    with pytest.raises(RuntimeError):
        reading.read_file(ubl_invoice(), timeout=60)
    assert children[0].poll() is not None


def _without_contents(invoice: Invoice) -> Invoice:
    documents = tuple(
        dataclasses.replace(
            document, attachment=dataclasses.replace(document.attachment, content=None)
        )
        if document.attachment is not None
        else document
        for document in invoice.supporting_documents
    )
    return dataclasses.replace(invoice, supporting_documents=documents)


def _received(kind: str) -> tuple[bytes, bytes]:
    """A received file of the kind, and the XML Haflinger reads of it."""
    ubl = ubl_invoice(period=True, held=(("a.pdf", "application/pdf", b"%PDF-1.7"),))
    if kind == "cii":
        model = read_invoice(ubl_invoice(period=True), max_size=reading.MAX_SIZE).invoice
        cii = write_cii(model)
        return cii, cii
    if kind == "pdf":
        return plain_pdf(attachment=("factur-x.xml", ubl)), ubl
    return ubl, ubl


@pytest.mark.parametrize("kind", ["ubl", "cii", "pdf"])
def test_what_was_read_is_rebuilt_as_the_model(kind: str) -> None:
    """The child writes the model with Haflinger's `invoice_to_data`, without held files'
    contents, and the draft rebuilds it with `invoice_from_data` (ADR-005)."""
    received, xml = _received(kind)
    rebuilt = invoice_of_read(reading.read_file(received, timeout=60).values)
    assert rebuilt == _without_contents(read_invoice(xml, max_size=reading.MAX_SIZE).invoice)


def test_what_was_read_in_an_older_form_is_refused_to_be_read_again() -> None:
    with pytest.raises(MappingError, match="read the intake again"):
        invoice_of_read({"supporting_documents": [{"attachment": {"content": "3 bytes"}}]})


# REQ-003-D076
def test_a_pdf_haflinger_stops_looking_in_for_its_time_is_out_of_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def slow(*_: object, **__: object) -> NoReturn:
        raise TimeLimitError("the PDF takes more than 3 s to look for the invoice in")

    monkeypatch.setattr(reading_child, "extract_xml", slow)
    (first,) = reading_child.lines(plain_pdf(), "pdf", reading.MAX_SIZE, 60, 45)
    assert first["outcome"] == "time limit"
    stdout = json.dumps(first).encode() + b"\n"
    with pytest.raises(reading.OutOfTime):
        reading.outcome(stdout, ended=False, error="")


def test_a_check_that_finds_nothing_has_its_verdict() -> None:
    """A check done is done, also where it found nothing (REQ-003-PRS-F006)."""
    read_line = {
        "outcome": "read",
        "values": {"number": "R-1"},
        "findings": [],
        "checks": ["Official rules", "German VAT check"],
        "held": [],
        "xml_sha256": "0" * 64,
    }
    checks: list[dict[str, object]] = [
        {"list": "Official rules", "findings": []},
        {"list": "German VAT check", "findings": []},
    ]
    stdout = b"".join(json.dumps(line).encode() + b"\n" for line in (read_line, *checks))
    assert reading.outcome(stdout, ended=False, error="").findings == ()


def test_the_child_names_each_check_it_did() -> None:
    lines = list(reading_child.lines(ubl_invoice(), "xml", reading.MAX_SIZE, 60, 45))
    assert [line.get("list") for line in lines[1:]] == ["Official rules", "German VAT check"]


# REQ-003-D073
def test_what_was_read_beyond_the_limit_is_too_large(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reading, "MAX_VALUES", 100)
    with pytest.raises(reading.TooLarge, match="what was read"):
        reading.read_file(ubl_invoice(), timeout=60)


# REQ-003-D062
@pytest.mark.skipif(not Path("/proc/self/oom_score_adj").exists(), reason="Linux only")
def test_the_reading_is_ended_first_for_memory() -> None:
    # The child, and a process it starts, as Saxon's worker.
    script = (
        "import subprocess, sys\n"
        "from haflinger_saddle import reading_child\n"
        "reading_child.first_to_end()\n"
        "own = open('/proc/self/oom_score_adj').read().strip()\n"
        "started = subprocess.check_output([sys.executable, '-c', "
        "\"print(open('/proc/self/oom_score_adj').read().strip())\"]).decode().strip()\n"
        "print(own, started)\n"
    )
    run = subprocess.run([sys.executable, "-c", script], capture_output=True, check=True)  # noqa: S603 - the test's own script
    assert run.stdout.decode().split() == ["1000", "1000"]
